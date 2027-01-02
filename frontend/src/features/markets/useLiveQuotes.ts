import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest } from "@/services/apiClient";

export interface LiveQuote {
  symbol: string;
  name: string;
  exchange: string;
  kind: "INDEX" | "INDEX_FUND" | "STOCK";
  currency: string;
  price: number;
  change: number | null;
  change_pct: number | null;
  as_of: string | null;
  status: "LIVE" | "LAST_PRICE";
  source: string;
}

export interface QuoteSource {
  provider: string;
  covers: string;
  state: "OK" | "OFF" | "NEEDS_TERMS" | "NO_KEY" | "ERROR";
  message: string;
}

/** Latest Indian and US prices. The providers allow personal use only, so only the owner may load them. */
export function useLiveQuotes() {
  const { user } = useAuth();
  return useQuery({
    queryKey: ["live-quotes"],
    queryFn: ({ signal }) =>
      apiRequest<{ items?: LiveQuote[]; sources?: QuoteSource[]; fetched_at?: string }>("/market-data/quotes/latest", { signal }),
    enabled: Boolean(user?.is_super_admin),
    refetchInterval: 10_000,
    retry: 1,
  });
}
