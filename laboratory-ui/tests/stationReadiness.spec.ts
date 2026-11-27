import {expect, test, type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

const origin = 'http://127.0.0.1:18796';
const location = origin + '/harmonic_lab/?service=body&projection=harmocap';
const panel = new URL('../../laboratory-control/', import.meta.url);

async function station(page: Page, surface = 'harmocap') {
  const isAudio = surface === 'spatializer';
  const service = isAudio ? 'audio' : 'body';
  const body = {id: service, label: isAudio ? 'Spatializer' : 'Weaver', status: 'stopped', enabled: true, installed: true,
    url: null as string | null, harmocapProjectionReady: false, projectionReady: false};
  const host = {id: 'legion', label: 'Legion', online: true, services: [body],
    projectionSurfaces: [surface], profile: {services: {[service]: true}, environment: {}},
    job: null as null | {id: string, phase: string, services: string[], results: Record<string, {status: string, projection?: string}>}};
  const starts: Array<{id: string, service: string, projection?: string}> = [];
  await page.route(origin + '/**', route => {
    const {pathname} = new URL(route.request().url());
    if (pathname === '/room') {
      return route.fulfill({contentType: 'text/html', body: `<iframe
        src="/harmonic_lab/?service=${service}&projection=${surface}"></iframe>
        <script>window.receipts = [];
        window.addEventListener('message', event => window.receipts.push(event.data));</script>`});
    }
    if (pathname.endsWith('/api/status')) {
      return route.fulfill({json: {hosts: [host], csrf: 'test'}});
    }
    if (pathname.endsWith('/api/start')) {
      const request = route.request().postDataJSON();
      starts.push(request);
      host.job = {id: request.id, phase: 'starting', services: [service], results: {}};
      return route.fulfill({json: {job: host.job}});
    }
    const isScript = pathname.endsWith('/app.js');
    return route.fulfill({contentType: isScript ? 'text/javascript' : 'text/html',
      body: readFileSync(new URL(isScript ? 'app.js' : 'index.html', panel))});
  });
  return {body, host, starts};
}

test('a retained failure waits for an explicit retry across visits', async ({page}) => {
  const {body, host, starts} = await station(page);
  host.job = {id: 'failed-job', phase: 'finished', services: ['body'], results: {body: {status: 'failed'}}};
  await page.goto(location);
  await expect(page.getByText('No se pudo preparar HarMoCAP.', {exact: false})).toBeVisible();
  await page.reload();
  const retry = page.getByRole('button', {name: 'Reintentar'});
  await expect(retry).toBeEnabled();
  await expect(page.getByRole('link', {name: 'Configurar el laboratorio'})).toHaveAttribute('href', './');
  expect(starts).toHaveLength(0);
  await retry.click();
  await expect(page.getByText('Preparando HarMoCAP…', {exact: true})).toBeVisible();
  expect(starts.map(request => request.service)).toEqual(['body']);
  body.status = 'ready';
  body.url = 'http://localhost:8765/';
  body.harmocapProjectionReady = true;
  host.job = null;
  await page.getByRole('button', {name: 'Actualizar estado'}).click();
  await expect(page.getByRole('link', {name: 'Abrir interfaz'})).toHaveAttribute('href',
    'http://localhost:8765/?mode=a2ui&surface=harmocap');
  expect(starts).toHaveLength(1);
});

test('checking an existing service waits for the projection without starting again', async ({page}) => {
  const {body, starts} = await station(page);
  body.status = 'ready';
  body.url = 'http://localhost:8765/';
  await page.goto(location);
  await expect(page.getByText('Sus controles todavía no están disponibles', {exact: false})).toBeVisible();
  const check = page.getByRole('button', {name: 'Volver a comprobar'});
  await expect(check).toBeEnabled();
  await expect(page.getByText('Abrir interfaz', {exact: true})).not.toHaveAttribute('href', /./);
  body.harmocapProjectionReady = true;
  await check.click();
  await expect(page.getByText('HarMoCAP está listo.', {exact: true})).toBeVisible();
  expect(starts).toHaveLength(0);
});

test('the selected stopped service starts once after another job finishes', async ({page}) => {
  const {host, starts} = await station(page);
  host.job = {id: 'another-job', phase: 'starting', services: ['audio'], results: {}};
  await page.goto(location);
  await expect(page.getByText('El equipo está preparando otro instrumento.')).toBeVisible();
  expect(starts).toHaveLength(0);
  host.job = null;
  await page.getByRole('button', {name: 'Actualizar estado'}).click();
  await expect.poll(() => starts.length).toBe(1);
  await expect(page.getByText('Preparando HarMoCAP…', {exact: true})).toBeVisible();
});


test('Spatializer hands off to the room only after controls are ready', async ({page}) => {
  const {body: audio, host, starts} = await station(page, 'spatializer');
  await page.goto(origin + '/room');
  const room = page.frameLocator('iframe');
  await expect.poll(() => starts.length).toBe(1);
  expect(starts[0]).toMatchObject({service: 'audio', projection: 'spatializer'});

  audio.status = 'ready';
  audio.url = 'http://localhost:5050/';
  host.job = {id: starts[0].id, phase: 'finished', services: ['audio'],
    results: {audio: {status: 'failed', projection: 'failed'}}};
  await room.getByRole('button', {name: 'Actualizar estado'}).click();
  await expect(room.getByText('Spatializer está abierto, pero sus controles no están disponibles.',
    {exact: false})).toBeVisible();
  expect(await page.evaluate(() => (window as Window & {receipts?: unknown[]}).receipts)).toEqual([]);
  expect(starts).toHaveLength(1);

  await room.getByRole('button', {name: 'Reintentar'}).click();
  await expect.poll(() => starts.length).toBe(2);
  audio.projectionReady = true;
  host.job = {id: starts[1].id, phase: 'finished', services: ['audio'],
    results: {audio: {status: 'reused', projection: 'reused'}}};
  await room.getByRole('button', {name: 'Actualizar estado'}).click();
  await expect.poll(() => page.evaluate(() => (window as Window & {receipts?: unknown[]}).receipts))
    .toContainEqual({type: 'harmonic-lab-ready', surface: 'spatializer', host: 'legion', csrf: 'test'});
  expect(starts).toHaveLength(2);
});
