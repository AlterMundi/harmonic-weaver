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

export {basicCatalog};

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
