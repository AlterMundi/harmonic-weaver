import {useEffect, useRef, useState} from "react";
import {LabSurfaceView, processor, type LabSurface} from "../A2uiSurface";
import "../A2uiLab.css";

const catalog = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json";

export type FaceAction = {
  id: string;
  label: string;
  allowed: boolean;
  needsGesture?: boolean;
  unavailable: string;
  run: () => void;
};

export default function A2uiActions({group, actions}: {group: string; actions: FaceAction[]}) {
  const id = "face-local-" + group;
  const [surface, setSurface] = useState<LabSurface>();
  const current = useRef(actions);
  current.current = actions;
  const owner = useRef<ReturnType<typeof processor> | null>(null);
  const model = JSON.stringify(Object.fromEntries(actions.map(action =>
    [action.id, {label: action.label, allowed: action.allowed}])));
  const layout = JSON.stringify(actions.map(({id, unavailable}) => ({id, unavailable})));

  useEffect(() => {
    const receiver = processor({
      unifiedOutbound: true,
      outboundListener(message) {
        if (!("action" in message) || message.action.surfaceId !== id
            || message.action.sourceComponentId !== message.action.name) return;
        const picked = current.current.find(action => action.id === message.action.name);
        if (!picked?.allowed) return;
        if (picked.needsGesture && navigator.userActivation && !navigator.userActivation.isActive) return;
        picked.run();
      },
    });
    const controls = JSON.parse(layout) as Pick<FaceAction, "id" | "unavailable">[];
    receiver.processMessages({
      version: "1.0",
      createSurface: {
        surfaceId: id,
        catalogId: catalog,
        components: [
          {id: "root", component: "Row", children: controls.map(action => action.id)},
          ...controls.flatMap(action => [
            {id: action.id, component: "Button", child: action.id + "_label",
              "@checks": [{condition: {"@path": "/" + action.id + "/allowed"}, message: action.unavailable}],
              action: {event: {name: action.id}}},
            {id: action.id + "_label", component: "Text", text: {"@path": "/" + action.id + "/label"}},
          ]),
        ],
      },
    });
    owner.current = receiver;
    setSurface(receiver.getSurface(id));
    return () => {
      owner.current = null;
      receiver.dispose();
    };
  }, [id, layout]);

  useEffect(() => {
    owner.current?.processMessages({
      version: "1.0",
      updateDataModel: {surfaceId: id, path: "/", value: JSON.parse(model)},
    });
  }, [id, layout, model]);

  return <div className="face-a2ui-tuning">{surface && <LabSurfaceView surface={surface} />}</div>;
}
