import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {a2uiBase, LabSurfaceView, processor, type LabSurface} from "./A2uiSurface";
import "./style.css";
import "./A2uiLab.css";

const id = "guitar-local";
const endpoint = a2uiBase + id;
const numericFields = new Set([
  "power", "frequency", "neutral_us", "active_ms", "pause_ms", "duration_s",
  "start_us", "end_us", "settle_ms", "pulse_min_us", "pulse_max_us",
]);

function trialDraft(value: object) {
  return Object.fromEntries(Object.entries(value).map(([field, item]) => {
    if (field === "direction" && Array.isArray(item) && item.length === 1) return [field, item[0]];
    if (numericFields.has(field) && typeof item === "string") {
      if (!/^-?\d+$/.test(item)) throw new Error("Ingresá valores enteros para la prueba.");
      return [field, Number(item)];
    }
    return [field, item];
  }));
}

function Guitar() {
  const [surface, setSurface] = useState<LabSurface>();
  const [online, setOnline] = useState(false);
  const [status, setStatus] = useState("Conectando con la guitarra…");

  useEffect(() => {
    const lifetime = new AbortController();
    let connected = false;
    let pending = false;
    const receiver = processor({
      unifiedOutbound: true,
      async outboundListener(message) {
        if (!("action" in message) || !connected || message.action.surfaceId !== id) return;
        const action = message.action;
        const isStop = action.name === "stopGuitar";
        if (pending && !isStop) return;
        const context = {...action.context};
        if ((action.name === "startGuitar" || action.name === "saveGuitar")
            && context.settings && typeof context.settings === "object") {
          try {
            context.settings = trialDraft(context.settings);
          } catch {
            setStatus("Completá los ajustes con valores enteros.");
            return;
          }
          context.requestId = crypto.randomUUID();
        }
        if (!isStop) pending = true;
        setStatus("");
        try {
          const result = await fetch(endpoint + "/actions", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({...message, action: {...action, context}}),
            signal: lifetime.signal,
          });
          if (result.status === 409) setStatus("El controlador cambió. Revisá los ajustes antes de volver a aplicar.");
          else if (!result.ok) {
            const error = await result.json().catch(() => null);
            setStatus(typeof error?.error === "string" ? error.error : "La guitarra no aceptó la operación.");
          } else setStatus("Solicitud aceptada.");
        } catch {
          if (!lifetime.signal.aborted) setStatus("No se pudo confirmar la operación.");
        } finally {
          if (!isStop) pending = false;
        }
      },
    });

    const events = new EventSource(endpoint + "/events");
    events.onmessage = (event) => {
      try {
        const messages = JSON.parse(event.data);
        if (messages[0]?.createSurface?.surfaceId === id && receiver.getSurface(id)) {
          receiver.processMessages({version: "1.0", deleteSurface: {surfaceId: id}});
        }
        receiver.processMessages(messages);
        const next = receiver.getSurface(id);
        if (!next) return;
        if (!connected) {
          connected = true;
          setOnline(true);
          setStatus("");
        }
        setSurface(next);
      } catch {
        setStatus("No se pudo leer el estado de la guitarra.");
      }
    };
    events.onerror = () => {
      connected = false;
      setOnline(false);
      setStatus("Reconectando con la guitarra…");
    };
    return () => {
      lifetime.abort();
      events.close();
      receiver.dispose();
    };
  }, []);

  return (
    <main className="a2ui-lab">
      <a href="/">Panel del controlador</a>
      <h1>H.B. Guitar</h1>
      <section aria-label="Controles de la guitarra" inert={!online}>
        {surface && <LabSurfaceView surface={surface} />}
      </section>
      <p role="status">{status}</p>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Guitar />);
