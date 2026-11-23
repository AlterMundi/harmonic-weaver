import {useEffect, useRef, useState} from "react";
import {basicCatalog, LabSurfaceView, processor, type LabSurface} from "../A2uiSurface";
import {FACE_SURFACE, faceDocument, faceTuningAction} from "./tuningSurface";
import "../A2uiLab.css";

export default function A2uiTuning({fundamental, recording, change}: {
  fundamental: number;
  recording: boolean;
  change: (hz: number) => boolean;
}) {
  const [surface, setSurface] = useState<LabSurface>();
  const [status, setStatus] = useState("");
  const input = useRef({change, fundamental});
  input.current = {change, fundamental};
  const surfaceProcessor = useRef<ReturnType<typeof processor> | null>(null);

  useEffect(() => {
    const current = processor({
      unifiedOutbound: true,
      outboundListener(message) {
        if (!("action" in message)) return;
        const hz = faceTuningAction(message.action);
        if (hz === undefined) return;
        if (input.current.change(hz)) setStatus("Afinación aplicada.");
      },
    });
    current.processMessages(faceDocument(basicCatalog.id, input.current.fundamental));
    setSurface(current.getSurface(FACE_SURFACE));
    surfaceProcessor.current = current;
    return () => {
      surfaceProcessor.current = null;
      current.dispose();
    };
  }, []);

  useEffect(() => {
    surfaceProcessor.current?.processMessages({
      version: "1.0",
      updateDataModel: {surfaceId: FACE_SURFACE, path: "/fundamentalHz", value: fundamental},
    });
  }, [fundamental, recording]);

  return (
    <div className="face-a2ui-tuning">
      <div inert={recording}>{surface && <LabSurfaceView surface={surface} />}</div>
      <p role="status">{recording ? "Afinación fija durante el ensayo." : status}</p>
    </div>
  );
}
