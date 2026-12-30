import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type FormEvent,
  type PointerEvent,
} from "react";
import {
  api,
  explain,
  runCache,
  type LiveEvent,
  type LlmStatus,
  type Run,
} from "../api";
import {
  guessIdentity,
  MAX_BUNDLE_BYTES,
  readDrop,
  readInput,
  toZip,
  type BundleFile,
} from "../bundle";
import { formatBytes } from "../labels";
import { LivePipeline } from "./LivePipeline";

export function UploadView() {
  const [files, setFiles] = useState<BundleFile[]>([]);
  const [packageId, setPackageId] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [events, setEvents] = useState<LiveEvent[]>([]);
  const [llm, setLlm] = useState<LlmStatus | null>(null);
  const [consent, setConsent] = useState(false);

  useEffect(() => {
    api.llmStatus().then(setLlm, () => setLlm(null));
  }, []);
  const lightbox = useRef<HTMLDivElement>(null);
  const alert = useRef<HTMLParagraphElement>(null);

  // On narrow screens the message can land below the fold.
  useEffect(() => {
    alert.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [error]);

  const totalBytes = files.reduce((sum, file) => sum + file.bytes.length, 0);

  const accept = async (read: Promise<BundleFile[]>, fallbackName: string) => {
    setError(null);
    try {
      const loaded = await read;
      if (loaded.length === 0)
        return setError("No encontramos archivos en lo que soltaste.");
      if (
        loaded.reduce((sum, file) => sum + file.bytes.length, 0) >
        MAX_BUNDLE_BYTES
      )
        return setError(
          "El agente supera 100 MB. Quita datasets o binarios que no hagan falta para la auditoría.",
        );
      const identity = guessIdentity(
        loaded,
        fallbackName.replace(/\.zip$/i, ""),
      );
      setFiles(loaded);
      setPackageId(identity.packageId);
      setVersion(identity.version);
    } catch {
      setError(
        "No pudimos leer esos archivos. Si es un ZIP, verifica que no esté dañado ni cifrado.",
      );
    }
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    if (busy) return;
    const name = event.dataTransfer.files[0]?.name ?? "agente";
    void accept(readDrop(event.dataTransfer), name);
  };

  const onPick = (list: FileList | null) => {
    if (!list?.length) return;
    const first = list[0];
    void accept(
      readInput(list),
      first.webkitRelativePath.split("/")[0] || first.name,
    );
  };

  const onPointerMove = (event: PointerEvent) => {
    const box = lightbox.current?.getBoundingClientRect();
    if (!box) return;
    lightbox.current!.style.setProperty("--x", `${event.clientX - box.left}px`);
    lightbox.current!.style.setProperty("--y", `${event.clientY - box.top}px`);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setEvents([]);
    let completed = false;
    try {
      await api.streamBundle(
        packageId.trim(),
        version.trim(),
        toZip(files),
        (live) => {
          completed ||= live.type === "run";
          setEvents((list) => [...list, live]);
        },
        consent && Boolean(llm?.available),
      );
      if (!completed) throw new Error("stream ended early");
    } catch (failure) {
      setError(explain(failure, { packageId, version }));
      setBusy(false);
    }
  };

  const finish = (run: Run) => {
    runCache.set(run.run_id, run);
    window.location.hash = `#/runs/${run.run_id}`;
  };

  if (busy)
    return (
      <LivePipeline
        agent={packageId.trim()}
        version={version.trim()}
        events={events}
        onDone={finish}
      />
    );

  return (
    <div className="upload">
      <section className="upload-intro">
        <h1 className="display">
          Examina los archivos de tu agente antes de ponerlo a trabajar.
        </h1>
        <p className="lede">
          Arrastra la carpeta del agente o su ZIP. AQA lee sus archivos sin
          ejecutar nada y puntúa cada aspecto de calidad de 0 a 10.
        </p>
        {files.length === 0 && (
          <ul className="checklist">
            <li>16 aspectos con puntaje, justificación y cómo mejorarlos</li>
            <li>Nivel de riesgo y bloqueos que impiden usarlo</li>
            <li>Prompt, herramientas, seguridad, privacidad y autonomía</li>
            <li>Integridad, sintaxis y credenciales expuestas</li>
            <li>Pruebas de comportamiento listas para ejecutar con un LLM</li>
          </ul>
        )}

        {files.length > 0 && (
          <form className="identity" onSubmit={submit}>
            <div className="field">
              <label htmlFor="package-id">Identificador del agente</label>
              <input
                id="package-id"
                required
                maxLength={255}
                value={packageId}
                onChange={(event) => setPackageId(event.target.value)}
              />
            </div>
            <div className="field field-short">
              <label htmlFor="version">Versión</label>
              <input
                id="version"
                required
                maxLength={255}
                value={version}
                onChange={(event) => setVersion(event.target.value)}
              />
            </div>
            <div className="llm-row">
              {llm?.available ? (
                <label className="consent">
                  <input
                    type="checkbox"
                    checked={consent}
                    onChange={(event) => setConsent(event.target.checked)}
                  />
                  <span>
                    Ejecutar las pruebas de comportamiento con {llm.provider}
                    {llm.model ? ` (${llm.model})` : ""}. Esto envía el prompt y
                    las herramientas del agente al proveedor.
                  </span>
                </label>
              ) : (
                <p className="llm-off">
                  <span className="llm-dot" aria-hidden="true" />
                  Pruebas de comportamiento: se preparan, pero no se ejecutan.{" "}
                  <span className="quiet">
                    {llm?.reason ?? "No se pudo consultar el estado del LLM."}
                  </span>
                </p>
              )}
            </div>
            <button
              type="submit"
              className="primary"
              disabled={!packageId.trim() || !version.trim()}
            >
              Auditar archivos
            </button>
          </form>
        )}
        {error && (
          <p className="alert" role="alert" ref={alert}>
            {error}
          </p>
        )}
      </section>

      <div
        ref={lightbox}
        className={`lightbox${dragging ? " is-dragging" : ""}${files.length ? " has-files" : ""}`}
        onPointerMove={onPointerMove}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node))
            setDragging(false);
        }}
        onDrop={onDrop}
      >
        <span className="crop crop-tl" aria-hidden="true" />
        <span className="crop crop-tr" aria-hidden="true" />
        <span className="crop crop-bl" aria-hidden="true" />
        <span className="crop crop-br" aria-hidden="true" />

        {files.length === 0 ? (
          <div className="lightbox-empty">
            <p className="lightbox-title">
              Suelta aquí la carpeta o el ZIP del agente
            </p>
            <p className="lightbox-hint">
              Prompts, skills, manifiesto, herramientas y configuración, todo
              junto.
            </p>
            <div className="pickers">
              <label className="ghost">
                Elegir carpeta
                <input
                  type="file"
                  className="visually-hidden"
                  multiple
                  ref={(input) => input?.setAttribute("webkitdirectory", "")}
                  onChange={(event) => onPick(event.target.files)}
                />
              </label>
              <label className="ghost">
                Elegir ZIP
                <input
                  type="file"
                  accept=".zip,application/zip"
                  className="visually-hidden"
                  onChange={(event) => onPick(event.target.files)}
                />
              </label>
            </div>
          </div>
        ) : (
          <div className="specimen">
            <div className="specimen-head">
              <p>
                <strong>{files.length}</strong>{" "}
                {files.length === 1 ? "archivo" : "archivos"} ·{" "}
                {formatBytes(totalBytes)}
              </p>
              {!busy && (
                <button
                  type="button"
                  className="link-button"
                  onClick={() => setFiles([])}
                >
                  Quitar
                </button>
              )}
            </div>
            <ol
              className="specimen-list"
              style={{ "--count": files.length } as CSSProperties}
            >
              {files.map((file, index) => (
                <li key={file.path} style={{ "--i": index } as CSSProperties}>
                  <span className="path">{file.path}</span>
                  <span className="size">{formatBytes(file.bytes.length)}</span>
                </li>
              ))}
            </ol>
          </div>
        )}
      </div>
    </div>
  );
}
