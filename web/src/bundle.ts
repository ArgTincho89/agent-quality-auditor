import { unzipSync, zipSync, type Zippable } from "fflate";

export interface BundleFile {
  path: string;
  bytes: Uint8Array;
}

export const MAX_BUNDLE_BYTES = 100 * 1024 * 1024;
const JUNK = /(^|\/)(__MACOSX|\.DS_Store|Thumbs\.db|desktop\.ini|\.git)(\/|$)/i;

/** Drop OS junk and a single shared top folder, so a root agent.yaml stays at the root. */
export function normalize(files: BundleFile[]): BundleFile[] {
  const kept = files.filter(
    (file) => !file.path.endsWith("/") && !JUNK.test(file.path),
  );
  const tops = new Set(kept.map((file) => file.path.split("/")[0]));
  const strip =
    kept.length > 0 &&
    tops.size === 1 &&
    kept.every((file) => file.path.includes("/"));
  return kept
    .map((file) => ({
      ...file,
      path: strip ? file.path.slice(file.path.indexOf("/") + 1) : file.path,
    }))
    .sort((a, b) => a.path.localeCompare(b.path));
}

export function toZip(files: BundleFile[]): Uint8Array {
  const tree: Zippable = {};
  for (const file of files) tree[file.path] = file.bytes;
  return zipSync(tree, { level: 6 });
}

const bytesOf = async (file: File) => new Uint8Array(await file.arrayBuffer());

async function fromFile(file: File, path: string): Promise<BundleFile[]> {
  if (file.name.toLowerCase().endsWith(".zip")) {
    return Object.entries(unzipSync(await bytesOf(file))).map(
      ([entry, bytes]) => ({ path: entry, bytes }),
    );
  }
  return [{ path, bytes: await bytesOf(file) }];
}

async function fromEntry(
  entry: FileSystemEntry,
  prefix: string,
): Promise<BundleFile[]> {
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) =>
      (entry as FileSystemFileEntry).file(resolve, reject),
    );
    return fromFile(file, prefix + entry.name);
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  const children: FileSystemEntry[] = [];
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) =>
      reader.readEntries(resolve, reject),
    );
    if (batch.length === 0) break;
    children.push(...batch);
  }
  const nested = await Promise.all(
    children.map((child) => fromEntry(child, `${prefix}${entry.name}/`)),
  );
  return nested.flat();
}

/** Read a drop of folders, loose files or one ZIP. Entries must be taken synchronously. */
export function readDrop(transfer: DataTransfer): Promise<BundleFile[]> {
  const entries = [...transfer.items]
    .map((item) => item.webkitGetAsEntry())
    .filter((entry): entry is FileSystemEntry => entry !== null);
  return Promise.all(entries.map((entry) => fromEntry(entry, ""))).then((all) =>
    normalize(all.flat()),
  );
}

export async function readInput(list: FileList): Promise<BundleFile[]> {
  const files = await Promise.all(
    [...list].map((file) =>
      fromFile(file, file.webkitRelativePath || file.name),
    ),
  );
  return normalize(files.flat());
}

/** Prefill identity from a root manifest; the user can still edit both values. */
export function guessIdentity(
  files: BundleFile[],
  fallbackName: string,
): { packageId: string; version: string } {
  const manifest = files.find((file) =>
    /^(agent\.ya?ml|[^/]+\.agent\.yaml)$/i.test(file.path),
  );
  const text = manifest
    ? new TextDecoder().decode(manifest.bytes.slice(0, 64 * 1024))
    : "";
  const pick = (field: string) =>
    text
      .match(new RegExp(`^\\s+${field}:\\s*['"]?([^'"\\n#]+)`, "m"))?.[1]
      .trim();
  const slug = (pick("name") ?? fallbackName)
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return { packageId: slug || "agente", version: pick("version") ?? "1.0.0" };
}
