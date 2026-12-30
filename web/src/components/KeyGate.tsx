import { useState, type FormEvent } from "react";
import { setKey } from "../api";

export function KeyGate({ onSaved }: { onSaved: () => void }) {
  const [value, setValue] = useState("");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!value.trim()) return;
    setKey(value.trim());
    onSaved();
  };

  return (
    <section className="gate panel">
      <h1>Conecta con tu servidor de AQA</h1>
      <p>
        Escribe el valor de <code>AQA_API_TOKEN</code> con el que iniciaste la
        API. Se guarda solo en esta pestaña y se borra al cerrarla.
      </p>
      <form onSubmit={submit} className="gate-form">
        <label htmlFor="api-key">Clave de acceso local</label>
        <input
          id="api-key"
          type="password"
          autoComplete="off"
          autoFocus
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <button type="submit" className="primary" disabled={!value.trim()}>
          Guardar clave
        </button>
      </form>
    </section>
  );
}
