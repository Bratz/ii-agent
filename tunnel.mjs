/**
 * Public URL tunnel for ii-agent with auto-reconnect
 * Tunnels frontend (3000) and backend (9001) via localtunnel
 *
 * Usage: node tunnel.mjs
 */

import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const localtunnel = require('C:/Users/BHATTACHARYAMrSUBRAT/node_modules/localtunnel');

// Use unique subdomain to avoid collisions
const UID = 'avd5-' + Math.random().toString(36).slice(2, 6);

const tunnels = {};

async function startTunnel(name, port, subdomain) {
  const retry = async (attempt = 1) => {
    try {
      const tunnel = await localtunnel({ port, subdomain });
      tunnels[name] = tunnel;
      console.log(`[${new Date().toLocaleTimeString()}] ${name}: ${tunnel.url}`);

      tunnel.on('close', () => {
        console.log(`[${new Date().toLocaleTimeString()}] ${name} closed — reconnecting in 3s...`);
        tunnels[name] = null;
        setTimeout(() => retry(1), 3000);
      });

      tunnel.on('error', (err) => {
        console.error(`[${new Date().toLocaleTimeString()}] ${name} error: ${err.message} — reconnecting in 5s...`);
        tunnel.close();
        tunnels[name] = null;
        setTimeout(() => retry(attempt + 1), 5000);
      });

      return tunnel;
    } catch (err) {
      const delay = Math.min(attempt * 3000, 30000);
      console.error(`[${new Date().toLocaleTimeString()}] ${name} failed (attempt ${attempt}): ${err.message} — retry in ${delay / 1000}s`);
      await new Promise(r => setTimeout(r, delay));
      return retry(attempt + 1);
    }
  };
  return retry();
}

console.log(`\n  ii-agent tunnel (id: ${UID})\n`);

const [frontend, backend] = await Promise.all([
  startTunnel('Frontend', 3000, `${UID}-ui`),
  startTunnel('Backend',  9001, `${UID}-api`),
]);

console.log(`\n  Frontend: ${frontend?.url}`);
console.log(`  Backend:  ${backend?.url}`);
console.log(`\n  First visit: click "Click to Continue" on the warning page.`);
console.log(`  Ctrl+C to stop.\n`);

// Keep alive
setInterval(() => {}, 1 << 30);

process.on('SIGINT', () => {
  console.log('\nStopping tunnels...');
  Object.values(tunnels).forEach(t => t?.close());
  process.exit(0);
});
