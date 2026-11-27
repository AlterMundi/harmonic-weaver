import {A2uiSurface, MarkdownComponentContext, type ReactCatalogComponent} from "@a2ui/react";
import {MessageProcessor} from "@a2ui/web_core";
import {basicCatalog} from "@a2ui/web_core/catalogs/basic/v1";

export type LabSurface = NonNullable<ReturnType<MessageProcessor<ReactCatalogComponent>["getSurface"]>>;

export function processor(options?: ConstructorParameters<typeof MessageProcessor>[2]) {
  return new MessageProcessor<ReactCatalogComponent>([basicCatalog], undefined, {
    version: "1.0",
    ...options,
  });
}

function PlainText({markdown}: {markdown: string}) {
  return <>{markdown}</>;
}

export function LabSurfaceView({surface}: {surface: LabSurface}) {
  return (
    <MarkdownComponentContext.Provider value={PlainText}>
      <A2uiSurface surface={surface} />
    </MarkdownComponentContext.Provider>
  );
}

export const a2uiBase = "/api/a2ui/";

export function follow(
  id: string,
  receiver: ReturnType<typeof processor>,
  onSurface: (surface: LabSurface) => void,
  onDisconnected: () => void,
  query?: URLSearchParams,
) {
  const url = new URL(a2uiBase + id + "/live", location.href);
  if (query) url.search = query.toString();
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
        if (!initialized && receiver.getSurface(id)) {
          receiver.processMessages({version: "1.0", deleteSurface: {surfaceId: id}});
        }
        receiver.processMessages(JSON.parse(event.data));
        if (!initialized) {
          const surface = receiver.getSurface(id);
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
