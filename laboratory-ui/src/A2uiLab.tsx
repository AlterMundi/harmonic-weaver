import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import {A2uiSurface, MarkdownComponentContext, type ReactCatalogComponent} from "@a2ui/react";
import {MessageProcessor} from "@a2ui/web_core";
import {basicCatalog} from "@a2ui/web_core/catalogs/basic/v1";
import "./style.css";
import "./A2uiLab.css";

const endpoint = "/api/a2ui/weaver";

function PlainText({markdown}: {markdown: string}) {
  return <>{markdown}</>;
}

function Lab() {
  const [surface, setSurface] = useState<ReturnType<MessageProcessor<ReactCatalogComponent>["getSurface"]>>();
  const [status, setStatus] = useState("Abriendo Weaver…");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const lifetime = new AbortController();
    let busy = false;
    const processor = new MessageProcessor<ReactCatalogComponent>([basicCatalog], undefined, {
      version: "1.0",
      unifiedOutbound: true,
      async outboundListener(message) {
        if (!("action" in message) || busy) return;
        busy = true;
        setPending(true);
        setStatus("");
        try {
          const response = await fetch(endpoint + "/actions", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(message),
            signal: lifetime.signal,
          });
          const result = await response.json();
          if (response.status === 409) {
            processor.processMessages(result.messages);
            setStatus(result.message);
          } else if (response.ok) {
            processor.processMessages(result);
            setStatus("Cambio aplicado.");
          } else {
            setStatus("Weaver no pudo aplicar el cambio.");
          }
        } catch {
          if (!lifetime.signal.aborted) setStatus("No se pudo confirmar el cambio. Recargá para ver el estado actual.");
        } finally {
          busy = false;
          if (!lifetime.signal.aborted) setPending(false);
        }
      },
    });

    async function open() {
      try {
        const response = await fetch(endpoint, {signal: lifetime.signal, cache: "no-store"});
        if (!response.ok) throw new Error("Weaver unavailable");
        const messages = await response.json();
        if (lifetime.signal.aborted) return;
        processor.processMessages(messages);
        const nextSurface = processor.getSurface("weaver");
        if (!nextSurface) throw new Error("Missing Weaver surface");
        setSurface(nextSurface);
        setStatus("");
      } catch {
        if (!lifetime.signal.aborted) setStatus("No se pudo abrir Weaver. Recargá la página.");
      }
    }

    void open();
    return () => {
      lifetime.abort();
      processor.dispose();
    };
  }, []);

  return (
    <main className="a2ui-lab">
      <a href="./">Laboratorio corporal</a>
      <h1>Weaver</h1>
      <section aria-label="Controles de Weaver" aria-busy={pending} inert={pending}>
        {surface && (
          <MarkdownComponentContext.Provider value={PlainText}>
            <A2uiSurface surface={surface} />
          </MarkdownComponentContext.Provider>
        )}
      </section>
      <p role="status">{status}</p>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Lab />);
