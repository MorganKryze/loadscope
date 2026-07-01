import http from 'k6/http';
import { sleep } from 'k6';

function buildStages() {
  const max = parseInt(__ENV.MAX_VUS || '200', 10);
  const dur = __ENV.STAGE_DURATION || '30s';
  const steps = parseInt(__ENV.STEPS || '5', 10);
  const stages = [];
  for (let i = 1; i <= steps; i++) {
    stages.push({ target: Math.round((max * i) / steps), duration: dur });
  }
  return stages;
}

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: buildStages(),
      gracefulRampDown: '0s',
    },
  },
  // These thresholds ARE the operational definition of "max users".
  thresholds: {
    http_req_duration: ['p(95)<' + (__ENV.P95_MS || '500')],
    http_req_failed: ['rate<' + (__ENV.ERR_RATE || '0.01')],
  },
};

export default function () {
  http.get(__ENV.TARGET_URL);
  sleep(1);
}

export function handleSummary(data) {
  const out = { testid: __ENV.TESTID || '', verdict: 'pass', thresholds: {} };
  for (const name of Object.keys(data.metrics)) {
    const th = data.metrics[name].thresholds;
    if (!th) continue;
    out.thresholds[name] = {};
    for (const src of Object.keys(th)) {
      out.thresholds[name][src] = { ok: th[src].ok };
      if (!th[src].ok) out.verdict = 'fail';
    }
  }
  const path = __ENV.SUMMARY_OUT || 'summary.json';
  const res = {};
  res[path] = JSON.stringify(out, null, 2);
  return res;
}
