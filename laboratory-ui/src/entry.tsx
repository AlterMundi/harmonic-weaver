// Load only the selected instrument. The facial mirror never starts the host runtime.
const mode = new URLSearchParams(location.search).get('mode');
if (mode === 'a2ui') {
  import('./A2uiLab').catch(() => {
    document.getElementById('root')!.textContent = 'No se pudo abrir Weaver. Recargá la página.';
  });
} else if (mode === 'face') {
  import('./face/App').then(({mount}) => mount()).catch(() => {
    document.getElementById('root')!.textContent = 'No se pudo abrir el espejo. Recargá la página.';
  });
} else {
  import('./main');
}
