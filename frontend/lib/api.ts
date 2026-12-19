export type Budget = "low" | "medium" | "high";

export type RecommendationCard = {
  restaurant_id: string;
  name: string;
  cuisines: string[];
  rating: number;
  votes: number;
  cost_for_two: number;
  location: string;
  explanation: string;
};

export type RecommendationResponse = {
  status: "ok" | "fallback" | "empty";
  source: "llm" | "fallback" | null;
  summary: string;
  relaxations: string[];
  recommendations: RecommendationCard[];
  known_locations?: string[];
};

export type SearchPayload = {
  location: string;
  budget: Budget;
  cuisine: string;
  min_rating: number;
  preferences: string;
};

const API_PREFIX = "/backend";

async function readError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") {
      return body.detail;
    }
  } catch {
    // Fall through to the status text.
  }
  return `Request failed (${response.status}).`;
}

export async function fetchLocations(): Promise<string[]> {
  const response = await fetch(`${API_PREFIX}/meta/locations`);
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  const body = (await response.json()) as { locations: string[] };
  return body.locations;
}

export async function fetchCuisines(): Promise<string[]> {
  const response = await fetch(`${API_PREFIX}/meta/cuisines`);
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  const body = (await response.json()) as { cuisines: string[] };
  return body.cuisines;
}

export async function fetchRecommendations(
  payload: SearchPayload,
): Promise<RecommendationResponse> {
  const response = await fetch(`${API_PREFIX}/recommendations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return (await response.json()) as RecommendationResponse;
}
