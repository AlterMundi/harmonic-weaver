import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {a2uiBase, follow, LabSurfaceView, processor as createProcessor, type LabSurface} from "./A2uiSurface";
import "./style.css";
import "./A2uiLab.css";

const selected = new URLSearchParams(location.search).get("surface");
const mainSurface = selected === "shaper" || selected === "harmocap" ? selected : "weaver";
const name = {weaver: "Weaver", shaper: "Shaper", harmocap: "HarMoCAP"}[mainSurface];

function Lab() {
  const [surface, setSurface] = useState<LabSurface>();
  const [online, setOnline] = useState(false);
  const [status, setStatus] = useState(`Abriendo ${name}…`);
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
        if (instrument !== mainSurface && instrument !== "spatializer") return;
        const statusFor = instrument === mainSurface ? setStatus : setSpatialStatus;
        busy = true;
        setPending(true);
        statusFor("");
        try {
          const response = await fetch(a2uiBase + instrument + "/actions", {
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
    const unfollow = follow(mainSurface, processor, (next) => {
      connected = true;
      setSurface(next);
      setOnline(true);
      setStatus("");
    }, () => {
      connected = false;
      setOnline(false);
      setStatus(`Reconectando con ${name}…`);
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
      <h1>{name}</h1>
      <section aria-label={`Controles de ${name}`} aria-busy={pending} inert={pending || !online}>
        {surface && <LabSurfaceView surface={surface} />}
      </section>
      <p role="status">{status}</p>
      {mainSurface === "weaver" && <section aria-label="Spatializer">
        <h2>Spatializer</h2>
        {!watchSpatializer && <button type="button" onClick={() => setWatchSpatializer(true)}>Ver estado del motor</button>}
        {spatializer && <div inert={pending}><LabSurfaceView surface={spatializer} /></div>}
        <p role="status">{spatialStatus}</p>
      </section>}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Lab />);
