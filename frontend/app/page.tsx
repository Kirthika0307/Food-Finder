"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

import {
  fetchCuisines,
  fetchLocations,
  fetchRecommendations,
  type Budget,
  type RecommendationResponse,
} from "@/lib/api";

const PREFERENCE_LIMIT = 500;
const EXAMPLE_LOCATIONS = [
  "Banashankari",
  "Indiranagar",
  "Koramangala",
  "Jayanagar",
  "Whitefield",
  "HSR",
  "BTM",
  "Malleshwaram",
];
const CUISINE_HINTS = ["Italian", "Chinese", "North Indian"];

const BUDGETS: { value: Budget; label: string }[] = [
  { value: "low", label: "Low (under ₹400)" },
  { value: "medium", label: "Medium (₹400–₹800)" },
  { value: "high", label: "High (above ₹800)" },
];

function formatCost(cost: number): string {
  return `₹${cost.toLocaleString("en-IN")}`;
}

function exampleLocations(known: string[]): string[] {
  const picked = EXAMPLE_LOCATIONS.filter((name) => known.includes(name));
  for (const name of known) {
    if (picked.length >= 8) break;
    if (!picked.includes(name)) picked.push(name);
  }
  return picked;
}

export default function Home() {
  const [locations, setLocations] = useState<string[]>([]);
  const [cuisines, setCuisines] = useState<string[]>([]);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [location, setLocation] = useState("");
  const [budget, setBudget] = useState<Budget>("medium");
  const [cuisine, setCuisine] = useState("");
  const [minRating, setMinRating] = useState("3.5");
  const [preferences, setPreferences] = useState("");
  const [loadingMeta, setLoadingMeta] = useState(true);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RecommendationResponse | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function loadMeta() {
      try {
        const [nextLocations, nextCuisines] = await Promise.all([
          fetchLocations(),
          fetchCuisines(),
        ]);
        if (!cancelled) {
          setLocations(nextLocations);
          setCuisines(nextCuisines);
        }
      } catch (caught) {
        if (!cancelled) {
          setCatalogError(
            caught instanceof Error
              ? caught.message
              : "Catalog is not loaded. Run `python ingest.py`.",
          );
        }
      } finally {
        if (!cancelled) setLoadingMeta(false);
      }
    }
    void loadMeta();
    return () => {
      cancelled = true;
    };
  }, []);

  const cuisineHints = useMemo(() => {
    const preferred = CUISINE_HINTS.filter((name) => cuisines.includes(name));
    return (preferred.length ? preferred : cuisines).slice(0, 3);
  }, [cuisines]);

  const showResults = Boolean(error || result || searching);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearching(true);
    setError(null);
    try {
      const next = await fetchRecommendations({
        location,
        budget,
        cuisine: cuisine.trim(),
        min_rating: Number(minRating),
        preferences,
      });
      setResult(next);
    } catch (caught) {
      setResult(null);
      setError(caught instanceof Error ? caught.message : "Could not run this search.");
    } finally {
      setSearching(false);
    }
  }

  return (
    <>
      <header className="border-b border-hairline bg-soft-aqua-wash">
        <div className="mx-auto flex max-w-[1200px] items-center gap-4 px-4 py-4 md:px-6">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-hairline bg-surface text-deep-aqua">
            <UtensilsIcon />
          </div>
          <div>
            <h1 className="font-display text-[22px] leading-7 tracking-[-0.25px] text-ink md:text-[28px] md:leading-[34px] md:tracking-[-0.4px]">
              Food Finder
            </h1>
            <p className="text-[13px] leading-[18px] text-muted-text">
              Bengaluru localities from the catalog.
            </p>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1200px] flex-1 px-4 py-6 md:px-6">
        {loadingMeta ? (
          <p className="text-center text-[15px] text-muted-text">Loading catalog…</p>
        ) : catalogError ? (
          <section className="rounded-xl border border-error-border bg-error-bg p-6" role="alert">
            <h2 className="font-display text-lg text-error-text">Catalog is not loaded</h2>
            <p className="mt-2 text-[15px] text-error-text">{catalogError}</p>
          </section>
        ) : (
          <div
            className={
              showResults
                ? "grid grid-cols-1 items-start gap-6 lg:grid-cols-[380px_1fr]"
                : "flex justify-center"
            }
          >
            <section
              aria-labelledby="form-heading"
              className={`rounded-xl border border-hairline bg-surface p-6 ${
                showResults ? "lg:sticky lg:top-6" : "w-full max-w-[420px]"
              }`}
            >
              <h2 id="form-heading" className="mb-4 font-display text-lg text-ink">
                Find a restaurant
              </h2>
              <form className="flex flex-col gap-4" onSubmit={onSubmit}>
                <label className="flex flex-col gap-1" htmlFor="location">
                  <span className="text-sm font-semibold text-ink">Location</span>
                  <select
                    id="location"
                    required
                    value={location}
                    onChange={(event) => setLocation(event.target.value)}
                    className="min-h-11 rounded-lg border border-hairline bg-surface px-3 text-[15px] text-ink outline-none focus:border-primary-aqua focus:ring-2 focus:ring-primary-aqua/30"
                  >
                    <option value="">Select a Bengaluru locality</option>
                    {locations.map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-1" htmlFor="budget">
                  <span className="text-sm font-semibold text-ink">Budget for two</span>
                  <select
                    id="budget"
                    required
                    value={budget}
                    onChange={(event) => setBudget(event.target.value as Budget)}
                    className="min-h-11 rounded-lg border border-hairline bg-surface px-3 text-[15px] text-ink outline-none focus:border-primary-aqua focus:ring-2 focus:ring-primary-aqua/30"
                  >
                    {BUDGETS.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="flex flex-col gap-1" htmlFor="cuisine">
                  <span className="text-sm font-semibold text-ink">Cuisine (optional)</span>
                  <input
                    id="cuisine"
                    list="cuisine-options"
                    value={cuisine}
                    onChange={(event) => setCuisine(event.target.value)}
                    placeholder="Any cuisine"
                    autoComplete="off"
                    className="min-h-11 rounded-lg border border-hairline bg-surface px-3 text-[15px] text-ink outline-none placeholder:text-muted-text focus:border-primary-aqua focus:ring-2 focus:ring-primary-aqua/30"
                  />
                  <datalist id="cuisine-options">
                    {cuisines.map((name) => (
                      <option key={name} value={name} />
                    ))}
                  </datalist>
                  {cuisineHints.length > 0 ? (
                    <span className="text-[13px] text-muted-text">
                      Suggestions: {cuisineHints.join(", ")}
                    </span>
                  ) : null}
                </label>

                <label className="flex flex-col gap-1" htmlFor="min_rating">
                  <span className="text-sm font-semibold text-ink">Minimum rating</span>
                  <input
                    id="min_rating"
                    type="number"
                    min={0}
                    max={5}
                    step={0.1}
                    required
                    value={minRating}
                    onChange={(event) => setMinRating(event.target.value)}
                    className="min-h-11 rounded-lg border border-hairline bg-surface px-3 text-[15px] tabular-nums text-ink outline-none focus:border-primary-aqua focus:ring-2 focus:ring-primary-aqua/30"
                  />
                  <span className="text-[13px] text-muted-text">Scale from 0 to 5, default 3.5</span>
                </label>

                <label className="flex flex-col gap-1" htmlFor="preferences">
                  <span className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-ink">
                      Additional preferences (optional)
                    </span>
                    <span className="font-mono text-xs tabular-nums text-muted-text">
                      {preferences.length} / {PREFERENCE_LIMIT}
                    </span>
                  </span>
                  <textarea
                    id="preferences"
                    rows={3}
                    maxLength={PREFERENCE_LIMIT}
                    value={preferences}
                    onChange={(event) => setPreferences(event.target.value)}
                    placeholder="quick service"
                    className="rounded-lg border border-hairline bg-surface px-3 py-2 text-[15px] text-ink outline-none placeholder:text-muted-text focus:border-primary-aqua focus:ring-2 focus:ring-primary-aqua/30"
                  />
                </label>

                <button
                  type="submit"
                  disabled={searching}
                  className="inline-flex min-h-11 items-center justify-center rounded-full bg-deep-aqua px-6 text-sm font-semibold text-on-aqua hover:bg-primary-aqua disabled:cursor-wait disabled:opacity-70"
                >
                  {searching ? "Finding restaurants…" : "Show recommendations"}
                </button>
              </form>
            </section>

            {showResults ? (
              <section aria-live="polite" className="flex flex-col gap-4">
                {searching ? <ResultSkeletons /> : null}
                {!searching && error ? (
                  <article className="rounded-xl border border-error-border bg-error-bg p-6" role="alert">
                    <h2 className="font-display text-lg text-error-text">Could not run this search</h2>
                    <p className="mt-2 text-[15px] text-error-text">{error}</p>
                  </article>
                ) : null}
                {!searching && result?.status === "empty" ? (
                  <article className="flex flex-col gap-3 rounded-xl border border-hairline bg-surface p-6" role="status">
                    <h2 className="font-display text-lg text-ink">No restaurants to show</h2>
                    <p className="text-[15px] text-muted-text">{result.summary}</p>
                    {result.known_locations?.length ? (
                      <>
                        <p className="text-[13px] text-muted-text">Try a locality from the catalog:</p>
                        <div className="flex flex-wrap gap-2">
                          {exampleLocations(result.known_locations).map((name) => (
                            <button
                              key={name}
                              type="button"
                              onClick={() => setLocation(name)}
                              className="min-h-9 rounded-full border border-hairline bg-soft-aqua-wash px-4 text-sm font-semibold text-ink hover:border-primary-aqua hover:bg-primary-aqua hover:text-on-aqua"
                            >
                              {name}
                            </button>
                          ))}
                        </div>
                      </>
                    ) : null}
                  </article>
                ) : null}
                {!searching && result && result.recommendations.length > 0 ? (
                  <>
                    {result.relaxations.length > 0 ? (
                      <div className="rounded-xl bg-notice-bg px-4 py-3 text-[15px] text-notice-text" role="status">
                        <p>The search was widened. These steps ran in order:</p>
                        <ul className="mt-2 list-disc pl-5">
                          {result.relaxations.map((step) => (
                            <li key={step}>{step}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    <div className="flex flex-col gap-4" aria-label="Recommendations">
                      {result.recommendations.map((card) => (
                        <article
                          key={card.restaurant_id}
                          className="flex flex-col gap-3 rounded-xl border border-hairline bg-surface p-6"
                        >
                          <div className="flex items-start justify-between gap-3">
                            <h2 className="font-display text-lg text-ink">{card.name}</h2>
                            <span className="inline-flex min-h-7 items-center rounded-full bg-soft-aqua-wash px-2.5 text-xs font-semibold text-deep-aqua">
                              Rated {card.rating.toFixed(1)}
                            </span>
                          </div>
                          <p className="text-[15px] text-muted-text">
                            {card.cuisines.length ? `${card.cuisines.join(", ")} · ` : ""}
                            Rated {card.rating.toFixed(1)} · {formatCost(card.cost_for_two)} for two
                          </p>
                          <p className="text-[15px] text-ink">{card.explanation}</p>
                          <p className="text-[13px] text-muted-text">
                            {card.location} · {card.votes} votes
                          </p>
                        </article>
                      ))}
                    </div>
                  </>
                ) : null}
              </section>
            ) : null}
          </div>
        )}
      </main>
    </>
  );
}

function ResultSkeletons() {
  return (
    <div className="flex flex-col gap-4" aria-hidden="true">
      {[0, 1, 2].map((item) => (
        <div key={item} className="h-40 animate-pulse rounded-xl border border-hairline bg-surface" />
      ))}
    </div>
  );
}

function UtensilsIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" aria-hidden="true">
      <path
        d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10M16 3v18M16 3c2.5 0 4 2 4 5s-1.5 4-4 4"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
