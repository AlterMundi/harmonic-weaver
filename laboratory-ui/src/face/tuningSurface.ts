import {FACE_FUNDAMENTAL, FACE_MAX_HZ, FACE_MIN_HZ} from "./tuning";

export const FACE_SURFACE = "rostro";
const VALUE = "fundamentalHz";

export function faceDocument(catalogId: string, fundamentalHz: number) {
  return {
    version: "1.0" as const,
    createSurface: {
      surfaceId: FACE_SURFACE,
      catalogId,
      dataModel: {[VALUE]: fundamentalHz},
      components: [
        {id: "root", component: "Column", children: ["tuning", "apply_tuning", "reset_tuning"]},
        {id: "tuning", component: "Slider", label: "Fundamental del rostro (Hz)",
          min: FACE_MIN_HZ, max: FACE_MAX_HZ, steps: Math.round((FACE_MAX_HZ - FACE_MIN_HZ) * 10),
          value: {"@path": "/" + VALUE}},
        {id: "apply_tuning", component: "Button", child: "apply_label", action: {event: {
          name: "setFaceFundamental", context: {[VALUE]: {"@path": "/" + VALUE}},
        }}},
        {id: "apply_label", component: "Text", text: "Aplicar afinación"},
        {id: "reset_tuning", component: "Button", child: "reset_label", action: {event: {
          name: "setFaceFundamental", context: {[VALUE]: FACE_FUNDAMENTAL},
        }}},
        {id: "reset_label", component: "Text", text: "Volver a 40,4 Hz"},
      ],
    },
  };
}

export function faceTuningAction(action: {
  name: string;
  surfaceId: string;
  sourceComponentId: string;
  context: Record<string, unknown>;
}) {
  const hz = action.context[VALUE];
  if (action.name === "setFaceFundamental" && action.surfaceId === FACE_SURFACE &&
      ["apply_tuning", "reset_tuning"].includes(action.sourceComponentId) &&
      typeof hz === "number" && Number.isFinite(hz) && hz >= FACE_MIN_HZ && hz <= FACE_MAX_HZ) {
    return Math.round(hz * 10) / 10;
  }
  return undefined;
}
