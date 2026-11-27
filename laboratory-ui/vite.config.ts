import {defineConfig} from "vite";

export default defineConfig({
  build: {rollupOptions: {input: {laboratory: "index.html", guitar: "guitar.html"}}},
});
