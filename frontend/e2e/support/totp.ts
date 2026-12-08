import { createHash, createHmac } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

const STEP_SECONDS = 30;
const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function hotp(key: Buffer, counter: number): string {
  const message = Buffer.alloc(8);
  message.writeBigUInt64BE(BigInt(counter));
  const digest = createHmac("sha1", key).update(message).digest();
  const offset = (digest.at(-1) ?? 0) & 0x0f;
  const value = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}

export function fromBase32(secret: string): Buffer {
  let bits = "";
  for (const char of secret.replace(/=+$/, "").toUpperCase()) {
    bits += BASE32.indexOf(char).toString(2).padStart(5, "0");
  }
  const bytes = bits.match(/.{8}/g) ?? [];
  return Buffer.from(bytes.map((byte) => parseInt(byte, 2)));
}

/** The device key the seed gives an address (see backend/apps/access/seed.py). */
export function seededKey(email: string): Buffer {
  return createHash("sha1").update(`metc-seed:${email}`).digest();
}

// Each project runs in its own worker process, so the steps already used are
// kept in a file both can read. Playwright empties this folder before a run.
const USED_STEPS = join(process.cwd(), "test-results", "totp-steps.json");

function readUsed(): Record<string, number> {
  try {
    return JSON.parse(readFileSync(USED_STEPS, "utf8")) as Record<string, number>;
  } catch {
    return {};
  }
}

/**
 * A code the server has not seen yet for this key. A code works once, so
 * repeated sign-ins by one person move to the following time steps; the seed
 * widens the accepted window for end-to-end runs.
 */
export function nextCode(key: Buffer): string {
  const id = key.toString("hex");
  const used = readUsed();
  const now = Math.floor(Date.now() / 1000 / STEP_SECONDS);
  const step = Math.max(now, (used[id] ?? 0) + 1);
  used[id] = step;
  mkdirSync(dirname(USED_STEPS), { recursive: true });
  writeFileSync(USED_STEPS, JSON.stringify(used));
  return hotp(key, step);
}

// A key a test enrolled itself, kept beside the used steps for whoever runs over the same
// database afterwards (the review's picture sweep): the seed does not know it.
const ENROLLED = join(process.cwd(), "test-results", "totp-keys.json");

export function rememberKey(email: string, key: Buffer): void {
  let keys: Record<string, string> = {};
  try {
    keys = JSON.parse(readFileSync(ENROLLED, "utf8")) as Record<string, string>;
  } catch {
    // The first key of the run.
  }
  keys[email] = key.toString("hex");
  mkdirSync(dirname(ENROLLED), { recursive: true });
  writeFileSync(ENROLLED, JSON.stringify(keys));
}

export function rememberedKey(email: string): Buffer | undefined {
  try {
    const hex = (JSON.parse(readFileSync(ENROLLED, "utf8")) as Record<string, string>)[email];
    return hex === undefined ? undefined : Buffer.from(hex, "hex");
  } catch {
    return undefined;
  }
}
