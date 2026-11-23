import {useEffect, useRef, useState} from "react";
import {a2uiBase, follow, LabSurfaceView, processor, type LabSurface} from "../A2uiSurface";
import {validFundamental} from "./tuning";
import "../A2uiLab.css";

export default function A2uiTuning({recording, change}: {
  recording: boolean;
  change: (hz: number) => boolean;
}) {
  const [surface, setSurface] = useState<LabSurface>();
  const [confirmed, setConfirmed] = useState<number>();
  const [status, setStatus] = useState("Conectando afinación compartida…");
  const [pending, setPending] = useState(false);
  const busyTrial = useRef(recording);
  busyTrial.current = recording;

  useEffect(() => {
    const lifetime = new AbortController();
    let busy = false;
    let online = false;
    let unsubscribe: (() => void) | undefined;
    const current = processor({
      unifiedOutbound: true,
      async outboundListener(message) {
        if (!("action" in message) || busy || !online || busyTrial.current) return;
        busy = true;
        setPending(true);
        try {
          const response = await fetch(a2uiBase + "rostro/actions", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(message),
            signal: lifetime.signal,
          });
          if (response.status === 409) {
            setStatus("La afinación cambió en otra interfaz.");
          } else {
            setStatus(response.ok ? "Afinación aplicada." : "No se pudo aplicar la afinación.");
          }
        } catch {
          if (!lifetime.signal.aborted) setStatus("No se pudo confirmar la afinación.");
        } finally {
          busy = false;
          if (!lifetime.signal.aborted) setPending(false);
        }
      },
    });
    const stop = follow("rostro", current, (next) => {
      online = true;
      unsubscribe?.();
      const read = (hz: unknown) => {
        if (typeof hz === "number" && validFundamental(hz)) setConfirmed(hz);
      };
      read(next.dataModel.get("/fundamentalHz"));
      const subscription = next.dataModel.subscribe("/fundamentalHz", read);
      unsubscribe = () => subscription.unsubscribe();
      setSurface(next);
      setStatus("");
    }, () => {
      online = false;
      unsubscribe?.();
      unsubscribe = undefined;
      setSurface(undefined);
      setStatus("Reconectando afinación compartida…");
    });
    return () => {
      lifetime.abort();
      unsubscribe?.();
      stop();
      current.dispose();
    };
  }, []);

  useEffect(() => {
    if (!recording && confirmed !== undefined) change(confirmed);
  }, [recording, confirmed, change]);

  return (
    <div className="face-a2ui-tuning">
      <div inert={recording || pending}>{surface && <LabSurfaceView surface={surface} />}</div>
      <p role="status">{recording ? "Afinación fija durante el ensayo." : status}</p>
    </div>
  );
}
