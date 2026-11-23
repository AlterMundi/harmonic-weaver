import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {LabSurfaceView, processor as createProcessor, type LabSurface} from "./A2uiSurface";
import "./style.css";
import "./A2uiLab.css";

const api = "/api/a2ui/";

function follow(
  id: string,
  processor: ReturnType<typeof createProcessor>,
  onSurface: (surface: LabSurface) => void,
  onDisconnected: () => void,
) {
  const url = new URL(api + id + "/live", location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  let socket: WebSocket;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  let retryMs = 500;
  function connect() {
    socket = new WebSocket(url);
    let initialized = false;
    socket.onmessage = (event) => {
      if (stopped) return;
      try {
        if (!initialized && processor.getSurface(id)) {
          processor.processMessages({version: "1.0", deleteSurface: {surfaceId: id}});
        }
        processor.processMessages(JSON.parse(event.data));
        if (!initialized) {
          const surface = processor.getSurface(id);
          if (!surface) throw new Error("Missing surface");
          initialized = true;
          retryMs = 500;
          onSurface(surface);
        }
      } catch {
        socket.close();
      }
    };
    socket.onclose = () => {
      if (stopped) return;
      onDisconnected();
      timer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 5000);
    };
  }
  connect();
  return () => {
    stopped = true;
    clearTimeout(timer);
    socket.close();
  };
}

function Lab() {
  const [surface, setSurface] = useState<LabSurface>();
  const [online, setOnline] = useState(false);
  const [status, setStatus] = useState("Abriendo Weaver…");
  const [pending, setPending] = useState(false);
  const [watchSpatializer, setWatchSpatializer] = useState(false);
  const [spatializer, setSpatializer] = useState<LabSurface>();
  const [spatialStatus, setSpatialStatus] = useState("");
  const activeProcessor = useRef<ReturnType<typeof createProcessor> | null>(null);

  useEffect(() => {
    const lifetime = new AbortController();
    let busy = false;
    let connected = false;
    const processor = createProcessor({
      unifiedOutbound: true,
      async outboundListener(message) {
        if (!("action" in message) || busy || !connected) return;
        const instrument = message.action.surfaceId;
        if (instrument !== "weaver" && instrument !== "spatializer") return;
        const statusFor = instrument === "weaver" ? setStatus : setSpatialStatus;
        busy = true;
        setPending(true);
        statusFor("");
        try {
          const response = await fetch(api + instrument + "/actions", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(message),
            signal: lifetime.signal,
          });
          if (response.status === 409) {
            statusFor("El laboratorio cambió en otra interfaz. Revisá el estado y volvé a intentarlo.");
          } else if (response.ok) {
            statusFor("Cambio aplicado.");
          } else if (response.status === 503) {
            statusFor("No se pudo confirmar el cambio.");
          } else {
            statusFor("No se pudo aplicar el cambio.");
          }
        } catch {
          if (!lifetime.signal.aborted) statusFor("No se pudo confirmar el cambio.");
        } finally {
          busy = false;
          if (!lifetime.signal.aborted) setPending(false);
        }
      },
    });
    activeProcessor.current = processor;
    const unfollow = follow("weaver", processor, (next) => {
      connected = true;
      setSurface(next);
      setOnline(true);
      setStatus("");
    }, () => {
      connected = false;
      setOnline(false);
      setStatus("Reconectando con Weaver…");
    });
    return () => {
      lifetime.abort();
      unfollow();
      activeProcessor.current = null;
      processor.dispose();
    };
  }, []);

  useEffect(() => {
    const processor = activeProcessor.current;
    if (!watchSpatializer || !processor) return;
    setSpatialStatus("Consultando Spatializer…");
    return follow("spatializer", processor, (next) => {
      setSpatializer(next);
      setSpatialStatus("");
    }, () => {
      setSpatializer(undefined);
      setSpatialStatus("Reconectando con Spatializer…");
    });
  }, [watchSpatializer]);

  return (
    <main className="a2ui-lab">
      <a href="./">Laboratorio corporal</a>
      <h1>Weaver</h1>
      <section aria-label="Controles de Weaver" aria-busy={pending} inert={pending || !online}>
        {surface && <LabSurfaceView surface={surface} />}
      </section>
      <p role="status">{status}</p>
      <section aria-label="Spatializer">
        <h2>Spatializer</h2>
        {!watchSpatializer && <button type="button" onClick={() => setWatchSpatializer(true)}>Ver estado del motor</button>}
        {spatializer && <div inert={pending}><LabSurfaceView surface={spatializer} /></div>}
        <p role="status">{spatialStatus}</p>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Lab />);
