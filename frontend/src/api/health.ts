export interface Health {
  status: string;
  database: string;
}

export async function fetchHealth(): Promise<Health> {
  const response = await fetch("/api/v1/health/", { headers: { Accept: "application/json" } });
  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`);
  }
  return (await response.json()) as Health;
}
