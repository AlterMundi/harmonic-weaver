import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import {a2uiBase, follow, LabSurfaceView, processor as createProcessor, type LabSurface} from "./A2uiSurface";
import {VideoFollower, type Playback} from "./videoFollower";
import "./style.css";
import "./A2uiLab.css";

const selected = new URLSearchParams(location.search).get("surface");
const mainSurface = selected === "shaper" || selected === "harmocap" ? selected : "weaver";
const name = {weaver: "Weaver", shaper: "Shaper", harmocap: "HarMoCAP"}[mainSurface];

type VideoPreview = Playback & {sessionId: string; jobId: string; generation: string};

function HarMoCAPPreview({surface}: {surface: LabSurface}) {
  const video = useRef<HTMLVideoElement>(null);
  const [available, setAvailable] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const player = video.current;
    if (!player) return;
    let source = "";
    let target: Playback = {playing: false, position: 0, epoch: 0};
    const follower = new VideoFollower(player, () => target,
      () => setError("El navegador no pudo reproducir este video."));
    const onError = () => {
      if (source && player.error) setError("No se pudo abrir este video.");
    };
    player.addEventListener("error", onError);

    const update = (preview: VideoPreview | undefined) => {
      const parts = [preview?.sessionId, preview?.jobId, preview?.generation];
      const next = parts.every(part => typeof part === "string" && /^[0-9a-f]{32}$/.test(part))
        ? a2uiBase + "harmocap/preview/" + parts.join("/") : "";
      if (source !== next) {
        source = next;
        setError("");
        setAvailable(!!source);
        player.pause();
        if (source) player.src = source;
        else player.removeAttribute("src");
        player.load();
      }
      if (preview && source) {
        target = preview;
        follower.sync();
      }
    };
    const subscription = surface.dataModel.subscribe<VideoPreview>("/videoPreview", update);
    update(subscription.value);
    return () => {
      subscription.unsubscribe();
      follower.dispose();
      player.removeEventListener("error", onError);
      player.pause();
      player.removeAttribute("src");
      player.load();
    };
  }, [surface]);

  return <section className="harmocap-preview" hidden={!available} aria-label="Vista previa del video">
    <video ref={video} muted playsInline preload="metadata" aria-label="Video de seguimiento" />
    {error && <p role="status">{error}</p>}
  </section>;
}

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
      {mainSurface === "harmocap" && surface && online && <HarMoCAPPreview surface={surface} />}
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
