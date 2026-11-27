import {useEffect, useRef, useState, type FormEvent} from "react";
import {createRoot} from "react-dom/client";
import {a2uiBase, follow, LabSurfaceView, processor as createProcessor, type LabSurface} from "./A2uiSurface";
import {VideoFollower, type Playback} from "./videoFollower";
import "./style.css";
import "./A2uiLab.css";

const selected = new URLSearchParams(location.search).get("surface");
const mainSurface = selected === "shaper" || selected === "harmocap" ? selected : "weaver";
const name = {weaver: "Weaver", shaper: "Shaper", harmocap: "HarMoCAP"}[mainSurface];

type VideoPreview = Playback & {sessionId: string; jobId: string; generation: string};
type PreparedTake = {sessionId: string; exportId: string; mp4?: string; mkv?: string};
const routeViewPattern = /^[a-z0-9][a-z0-9_-]{0,79}(?:\.(?:[0-9]|[12][0-9]|3[01]))?$/;
const mediaId = (value: unknown): value is string => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);

function takeKey(take?: PreparedTake) {
  return take && [take.sessionId, take.exportId].every(mediaId) ? `${take.sessionId}/${take.exportId}` : "";
}

function PreparedTakeReview({surface, selection, clear}: {
  surface: LabSurface; selection: PreparedTake | undefined; clear: () => void;
}) {
  const [available, setAvailable] = useState<PreparedTake>();
  const video = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const binding = surface.dataModel.subscribe<PreparedTake>("/preparedTake", setAvailable);
    setAvailable(binding.value);
    return () => binding.unsubscribe();
  }, [surface]);
  const key = takeKey(available);
  const preview = key && takeKey(selection) === key && mediaId(available?.mp4) && available.mp4 === selection?.mp4
    ? a2uiBase + `harmocap/preview/${key}/${available.mp4}` : "";
  useEffect(() => {
    if (selection && !preview) clear();
  }, [preview, selection, clear]);
  useEffect(() => {
    setError(false);
    if (!preview) return;
    const player = video.current;
    player?.play().catch(exc => {
      if (exc.name !== "AbortError" && player?.isConnected) setError(true);
    });
    return () => player?.pause();
  }, [preview]);
  if (!key || !available) return null;
  return <section className="harmocap-preview" aria-label="Toma preparada">
    {preview && <video ref={video} controls playsInline preload="metadata" src={preview}
      aria-label="Toma preparada" onError={() => setError(true)} />}
    {error && <p role="status">No se pudo reproducir la toma.</p>}
    {(["mp4", "mkv"] as const).filter(format => mediaId(available[format])).map(format =>
      <p key={format}><a href={a2uiBase + `harmocap/take/${key}/${available[format]}/${format}`}>
        Descargar {format.toUpperCase()}</a></p>)}
  </section>;
}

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

type UploadTarget = {sessionId: string; sourceRevision: number; browserUploadLimit?: number};

function HarMoCAPUpload({surface}: {surface: LabSurface}) {
  const [target, setTarget] = useState<UploadTarget>();
  const [selection, setSelection] = useState<{file: File; target: UploadTarget}>();
  const [status, setStatus] = useState("");
  const [pending, setPending] = useState(false);
  const active = useRef<AbortController>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const update = () => {
      const observed = surface.dataModel.get("/") as UploadTarget | undefined;
      if (observed) setTarget({...observed});
    };
    const subscriptions = ["/sessionId", "/sourceRevision", "/browserUploadLimit"]
      .map(pointer => surface.dataModel.subscribe(pointer, update));
    update();
    return () => {
      for (const subscription of subscriptions) subscription.unsubscribe();
      active.current?.abort();
    };
  }, [surface]);

  const limit = target?.browserUploadLimit;
  if (!limit && !pending) return null;
  const stale = selection && (selection.target.sessionId !== target?.sessionId
    || selection.target.sourceRevision !== target?.sourceRevision);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current || !selection || !limit || stale) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setStatus("Cargando el video…");
    const {file, target: confirmed} = selection;
    const query = new URLSearchParams({name: file.name, session_id: confirmed.sessionId,
      source_revision: String(confirmed.sourceRevision)});
    try {
      const receipt = await fetch(a2uiBase + "harmocap/staged-video?" + query, {
        method: "POST", headers: {"Content-Type": "application/octet-stream", "X-HarMoCAP-Upload": "stage-video-v1"},
        body: file, signal: controller.signal,
      });
      const result = await receipt.json();
      if (receipt.ok && result.status === "staged") {
        setSelection(undefined);
        if (fileInput.current) fileInput.current.value = "";
        setStatus("Video cargado. Ya podés elegirlo en Videos para preparar.");
      } else if (receipt.status === 409) {
        setStatus("Cambió el estado del laboratorio. Revisá la fuente y volvé a elegir el archivo.");
      } else if ([411, 413, 415, 422].includes(receipt.status) && typeof result.detail === "string") {
        setStatus(result.detail);
      } else {
        setStatus("No se pudo confirmar la carga. Revisá Videos para preparar.");
      }
    } catch {
      if (!controller.signal.aborted) setStatus("No se pudo confirmar la carga. Revisá Videos para preparar.");
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <form onSubmit={submit} aria-label="Cargar un video para HarMoCAP">
    <label>Video para preparar{" "}
      <input ref={fileInput} type="file" accept=".mp4,.mov,.m4v,.webm,.mkv,.avi" disabled={pending || !limit}
        onChange={event => {
          const file = event.target.files?.[0];
          setStatus("");
          if (!file || !target || !limit) { setSelection(undefined); return; }
          if (!file.size || file.size > limit) {
            setStatus("Elegí un video de hasta 512 MiB.");
            setSelection(undefined);
            return;
          }
          setSelection({file, target});
        }} />
    </label>
    <button disabled={!selection || pending || !limit || !!stale}>Cargar video</button>
    <p role="status">{stale ? "Cambió la fuente. Volvé a elegir el video." : status}</p>
  </form>;
}

function PresetFiles({surface}: {surface: LabSurface}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [session, setSession] = useState("");
  const [file, setFile] = useState<File>();
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const request = useRef<AbortController | undefined>(undefined);
  useEffect(() => {
    const preset = surface.dataModel.subscribe<string[]>("/presetSelection", value => setSelected(value ?? []));
    const active = surface.dataModel.subscribe<string>("/sessionId", value => setSession(value ?? ""));
    setSelected(preset.value ?? []);
    setSession(active.value ?? "");
    return () => {
      preset.unsubscribe();
      active.unsubscribe();
      request.current?.abort();
    };
  }, [surface]);
  useEffect(() => {
    setFile(undefined);
    if (input.current) input.current.value = "";
  }, [session]);
  const match = /^([a-z0-9][a-z0-9_-]{0,79}):([a-f0-9]{64})$/.exec(selected[0] ?? "");
  const endpoint = a2uiBase + "weaver/preset-file";
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!session || !file || request.current) return;
    if (!file.size || file.size > 256 * 1024) {
      setStatus("Elegí un JSON de hasta 256 KiB.");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setStatus("");
    try {
      const response = await fetch(endpoint + "?" + new URLSearchParams({session_id: session}), {
        method: "POST", headers: {"Content-Type": "application/json"}, body: file, signal: controller.signal,
      });
      const result = await response.json();
      if (response.status === 201) {
        setStatus(`Preset guardado · ${result.name}`);
        setFile(undefined);
        if (input.current) input.current.value = "";
      } else if (response.status === 409) {
        setStatus("Cambió la sesión. Volvé a elegir el archivo.");
      } else {
        setStatus(typeof result.detail === "string" ? result.detail : "No se pudo guardar el preset.");
      }
    } catch {
      if (!controller.signal.aborted) setStatus("No se pudo confirmar si se guardó el preset. Revisá la lista.");
    } finally {
      request.current = undefined;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return <form aria-label="Archivos de presets" onSubmit={submit}>
    {match && <a href={`${endpoint}/${match[1]}/${match[2]}`}>Descargar preset seleccionado</a>}
    <label>Archivo de preset{" "}
      <input ref={input} type="file" accept="application/json,.json" disabled={busy}
        onChange={event => {setFile(event.target.files?.[0]); setStatus("");}} />
    </label>
    <button disabled={!session || !file || busy}>Importar preset</button>
    <p role="status">{status}</p>
  </form>;
}

function Lab() {
  const [surface, setSurface] = useState<LabSurface>();
  const [online, setOnline] = useState(false);
  const [status, setStatus] = useState(`Abriendo ${name}…`);
  const [pending, setPending] = useState(false);
  const [voiceRoute, setVoiceRoute] = useState("");
  const [watchSpatializer, setWatchSpatializer] = useState(false);
  const [spatializer, setSpatializer] = useState<LabSurface>();
  const [spatialStatus, setSpatialStatus] = useState("");
  const spatializerOnline = useRef(false);
  const [take, setTake] = useState<PreparedTake>();
  const clearTake = useRef(() => setTake(undefined)).current;
  const activeProcessor = useRef<ReturnType<typeof createProcessor> | null>(null);

  useEffect(() => {
    const lifetime = new AbortController();
    let busy = false;
    let connected = false;
    const processor = createProcessor({
      unifiedOutbound: true,
      async outboundListener(message) {
        if (!("action" in message) || busy) return;
        const instrument = message.action.surfaceId;
        if (instrument === "spatializer" ? !spatializerOnline.current : instrument !== mainSurface || !connected) return;
        if (instrument === "harmocap" && message.action.name === "reviewPreparedTake") {
          const next = message.action.context?.take as PreparedTake | undefined;
          if (takeKey(next) && mediaId(next?.mp4)) {
            setTake(previous => takeKey(previous) === takeKey(next) && previous?.mp4 === next?.mp4 ? undefined : next);
          }
          return;
        }
        if (instrument === "weaver" && message.action.name === "showVoiceRoute") {
          const selection = message.action.context?.selection;
          if (!Array.isArray(selection) || selection.length > 1) return;
          const route = selection[0];
          if (typeof route === "string" && routeViewPattern.test(route)) {
            openRoute(route);
          } else if (message.action.sourceComponentId === "return_to_weaver" && selection.length === 0) {
            openRoute("");
          } else {
            setStatus("Elegí una conexión para editar.");
          }
          return;
        }
        if (instrument === "spatializer" && message.action.name === "downloadSpatializerTake") {
          const {take, edition} = message.action.context ?? {};
          const takes = processor.getSurface("spatializer")?.dataModel.get("/takes") as
            Record<string, {edition: string}> | undefined;
          if (mediaId(take) && typeof edition === "string" && /^[0-9a-f]{64}$/.test(edition)
              && takes?.[take]?.edition === edition) {
            const link = document.createElement("a");
            link.href = a2uiBase + `spatializer/takes/${take}/${edition}`;
            link.download = "";
            document.body.append(link);
            link.click();
            link.remove();
          }
          return;
        }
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
            if (instrument === "weaver" && message.action.name === "removeVoiceRouteTerm") {
              const id = message.action.context?.routeId;
              if (typeof id === "string" && routeViewPattern.test(id)) openRoute(id);
            }
          } else if (response.status === 503) {
            statusFor(message.action.name === "controlSpatializerRecord"
              ? (message.action.context?.operation === "stop"
                ? "Spatializer todavía no confirmó el cierre de la toma."
                : "Spatializer todavía no confirmó el inicio de la toma.")
              : "No se pudo confirmar el cambio.");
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
    function followView(route: string) {
      return follow(mainSurface, processor, (next) => {
        connected = true;
        setSurface(next);
        setOnline(true);
        setStatus("");
      }, () => {
        connected = false;
        setOnline(false);
        setTake(undefined);
        setStatus(`Reconectando con ${name}…`);
      }, route ? new URLSearchParams({voice_route: route}) : undefined);
    }
    let unfollow = followView("");
    function openRoute(route: string) {
      unfollow();
      connected = false;
      setOnline(false);
      setSurface(undefined);
      setVoiceRoute(route);
      setStatus(route ? "Abriendo conexión…" : "Abriendo Weaver…");
      unfollow = followView(route);
    }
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
    const unfollow = follow("spatializer", processor, (next) => {
      spatializerOnline.current = true;
      setSpatializer(next);
      setSpatialStatus("");
    }, () => {
      spatializerOnline.current = false;
      setSpatializer(undefined);
      setSpatialStatus("Reconectando con Spatializer…");
    });
    return () => {
      spatializerOnline.current = false;
      unfollow();
    };
  }, [watchSpatializer]);

  return (
    <main className="a2ui-lab">
      <a href="./">Laboratorio corporal</a>
      <h1>{name}</h1>
      {mainSurface === "harmocap" && surface && online && <HarMoCAPPreview surface={surface} />}
      {mainSurface === "harmocap" && surface && online && <PreparedTakeReview surface={surface} selection={take} clear={clearTake} />}
      {mainSurface === "harmocap" && surface && online && <HarMoCAPUpload surface={surface} />}
      {mainSurface === "weaver" && !voiceRoute && surface && online && <PresetFiles surface={surface} />}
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
