#!/usr/bin/env node
/**
 * Sincroniza las cuotas locales de Antigravity con PersonalOS / VictorIA.
 *
 * Reutiliza el plugin instalado `usage-hud` si está disponible.
 * Uso:
 *   node scripts/sync_antigravity_usage.mjs [--url http://127.0.0.1:8000] [--file ./antigravity_usage.json]
 *
 * Variables opcionales:
 *   VICTORIA_SYNC_URL      URL base del servidor (por defecto http://127.0.0.1:8000)
 *   VICTORIA_TOKEN         Token Bearer si el envío es remoto por HTTP
 *   VICTORIA_SYNC_FILE     Ruta local alternativa para escribir el JSON atómicamente
 *   USAGE_HUD_DATA_MODULE  Ruta al módulo usage-data.mjs de usage-hud
 */
import { existsSync, mkdirSync, renameSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { pathToFileURL } from 'node:url';

const defaultUsageModule = join(
  homedir(),
  '.gemini',
  'config',
  'plugins',
  'usage-hud',
  'lib',
  'usage-data.mjs',
);
const usageModulePath = process.env.USAGE_HUD_DATA_MODULE || defaultUsageModule;

function parseArgs(argv) {
  const args = { dryRun: false, file: process.env.VICTORIA_SYNC_FILE || '' };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--dry-run') args.dryRun = true;
    else if (a === '--file' && argv[i + 1]) args.file = argv[++i];
    else if (a === '--url' && argv[i + 1]) args.url = argv[++i];
  }
  return args;
}

function buildPayload(snap) {
  return {
    generatedAtMs: snap.generatedAtMs || Date.now(),
    lsConnected: Boolean(snap.lsConnected),
    activeModel: snap.activeModel || '',
    credits: snap.credits
      ? {
          planName: snap.credits.planName || 'Plan',
          availablePrompt: Number(snap.credits.availablePrompt ?? 0),
          monthlyPrompt: Number(snap.credits.monthlyPrompt ?? 0),
          availableFlow: Number(snap.credits.availableFlow ?? 0),
          monthlyFlow: Number(snap.credits.monthlyFlow ?? 0),
        }
      : null,
    pools: (snap.pools || []).map((p) => ({
      title: p.title || 'Pool',
      remainingPct: Number(p.remainingPct ?? 0),
      remainingFraction: Number(p.remainingFraction ?? 0),
      resetTime: p.resetTime || '',
      countdown: p.countdown
        ? { text: p.countdown.text || '—', localTime: p.countdown.localTime || '—' }
        : { text: '—', localTime: '—' },
      isActivePool: Boolean(p.isActivePool),
    })),
    weekly: snap.weekly
      ? {
          totalWork: Number(snap.weekly.totalWork ?? 0),
          todayWork: Number(snap.weekly.todayWork ?? 0),
          totalTurns: Number(snap.weekly.totalTurns ?? 0),
        }
      : null,
  };
}

function writeSnapshotAtomic(targetPath, payload) {
  const dir = dirname(targetPath);
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true });
  const tmp = `${targetPath}.tmp`;
  writeFileSync(tmp, JSON.stringify(payload, null, 2), 'utf8');
  renameSync(tmp, targetPath);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!existsSync(usageModulePath)) {
    throw new Error(`No se encontró usage-hud en: ${usageModulePath}`);
  }
  const { getUsageSnapshot } = await import(pathToFileURL(usageModulePath).href);
  const snap = await getUsageSnapshot();
  if (!snap || (!snap.pools?.length && !snap.credits)) {
    throw new Error('No hay datos de cuotas de Antigravity disponibles ahora.');
  }

  const payload = buildPayload(snap);
  if (args.dryRun) {
    process.stdout.write(`${JSON.stringify(payload, null, 2)}\n`);
    return;
  }

  if (args.file) {
    writeSnapshotAtomic(args.file, payload);
    console.log(`Snapshot guardado en ${args.file}`);
    return;
  }

  const urlBase = (args.url || process.env.VICTORIA_SYNC_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
  const token = (process.env.VICTORIA_TOKEN || '').trim();
  const headers = { 'Content-Type': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${urlBase}/api/consumo/antigravity`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`HTTP ${res.status}: ${txt.slice(0, 200)}`);
  }
  const out = await res.json();
  console.log(`OK · Antigravity sincronizado con ${urlBase} (${(out.alertas || []).length} alerta(s) activa(s))`);
}

main().catch((err) => {
  console.error(`ERROR: ${err.message || err}`);
  process.exit(1);
});
