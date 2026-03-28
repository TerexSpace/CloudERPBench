import http from "k6/http";
import { check, sleep } from "k6";

const defaultStages = [
  { duration: "10s", target: 5 },
  { duration: "20s", target: 15 },
  { duration: "10s", target: 0 },
];

export const options = {
  stages: __ENV.STAGES ? JSON.parse(__ENV.STAGES) : defaultStages,
};

const PATTERN = __ENV.PATTERN || "p3";
const TENANT = __ENV.TENANT || "tenant-a";
const BASE_URL = __ENV.BASE_URL || defaultBase();
const PAUSE = parseFloat(__ENV.PAUSE || "0.5");

function defaultBase() {
  if (PATTERN === "p1") return "http://p1-monolith:8000";
  if (PATTERN === "p2") return "http://p2-modular:8001";
  return "http://api-gateway:8080";
}

function headers() {
  if (PATTERN === "p1") return { "Content-Type": "application/json" };
  return {
    "Content-Type": "application/json",
    "X-Tenant-ID": TENANT,
  };
}

export function setup() {
  let payload;
  if (PATTERN === "p1" || PATTERN === "p2") {
    payload = { sku: "SKU-1", on_hand: 200, reorder_point: 0 };
  } else {
    payload = { sku: "SKU-1", quantity: 200 };
  }
  http.post(`${BASE_URL}/inventory/replenish`, JSON.stringify(payload), { headers: headers() });
}

export default function () {
  const sku = `SKU-${Math.ceil(Math.random() * 5)}`;
  const quantity = Math.ceil(Math.random() * 3);
  const orderBody = JSON.stringify({ sku, quantity, tenant_id: TENANT });
  const res = http.post(`${BASE_URL}/orders`, orderBody, { headers: headers() });
  check(res, {
    "status is 200": (r) => r.status === 200,
  });
  sleep(PAUSE);
}
