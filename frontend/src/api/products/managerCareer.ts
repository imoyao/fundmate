import { http } from "@/utils/http";
import type { ApiResponse } from "@/api/types";

export type CareerWindow = "3y" | "5y" | "all";

export interface CareerSegmentMetrics {
  annualized_return_pct: number | null;
  annualized_reason?: string | null;
  max_drawdown_pct: number | null;
  drawdown_reason?: string | null;
  style_exposure: string | null;
  style_period: string | null;
  style_reason?: string | null;
  reason: string | null;
}

export interface CareerSegment {
  stint_key: string;
  company_id: number | null;
  company_name: string;
  org_type: string;
  start_date: string | null;
  end_date: string | null;
  is_current: boolean;
  representative: {
    fund_code: string;
    fund_name: string | null;
    fund_type: string | null;
    sibling_codes: string[];
  } | null;
  available: boolean;
  reason: string | null;
  return_pct: number | null;
  points: { date: string; value: number }[];
  metrics: CareerSegmentMetrics;
}

export interface CareerGap {
  kind: string;
  start: string | null;
  end: string | null;
  reason: string | null;
  level: number;
}

export interface CareerBreakpoint {
  date: string;
  kind: string;
  company_name: string;
}

export interface CareerStability {
  coverage: string;
  company_count: number;
  company_names: string[];
  stint_count: number;
  covered_years: number;
  gap_count: number;
  annualized_dispersion_pp: number | null;
  narrative: string;
  disclaimer: string;
}

export interface ManagerCareerResult {
  mgr_code: string;
  person_id: number | null;
  window: CareerWindow;
  include_history: boolean;
  identity_status: "confirmed" | "unconfirmed";
  identity_reason: string | null;
  benchmark_code: string;
  coverage: "available" | "partial" | "unavailable";
  reason: string | null;
  start: string | null;
  end: string | null;
  segments: CareerSegment[];
  gaps: CareerGap[];
  breakpoints: CareerBreakpoint[];
  company_bands: {
    stint_key: string;
    company_name: string;
    org_type: string;
    start: string | null;
    end: string | null;
    available: boolean;
    reason: string | null;
  }[];
  benchmark: {
    code: string;
    available: boolean;
    points: { date: string; value: number }[];
  };
  chain: { date: string; value: number }[];
  window_stats: {
    return_pct: number | null;
    annualized_return_pct?: number | null;
    reason: string | null;
  };
  stability: CareerStability;
  disclaimer: string;
}

export interface IdentityCandidateGroup {
  id: number;
  group_key: string;
  name: string;
  mgr_codes: string[];
  score: number | null;
  status: string;
  evidence: Record<string, unknown> | null;
  decided_by: string | null;
  decided_at: string | null;
  note: string | null;
}

export function getManagerCareer(
  mgrCode: string,
  window: CareerWindow = "5y",
  includeHistory = true
) {
  return http.request<ApiResponse<ManagerCareerResult>>(
    "get",
    "/api/products/manager-career/",
    { params: { mgr_code: mgrCode, window, include_history: includeHistory } }
  );
}

export function getManagerCareerCandidates(name?: string, status = "pending") {
  return http.request<ApiResponse<IdentityCandidateGroup[]>>(
    "get",
    "/api/products/manager-career/candidates/",
    { params: { name, status } }
  );
}

export function confirmManagerCareerLink(payload: {
  candidate_id?: number;
  group_key?: string;
  note?: string;
}) {
  return http.request<ApiResponse<Record<string, unknown>>>(
    "post",
    "/api/products/manager-career/confirm/",
    { data: payload }
  );
}

export function rejectManagerCareerLink(payload: {
  candidate_id?: number;
  group_key?: string;
  note?: string;
}) {
  return http.request<ApiResponse<Record<string, unknown>>>(
    "post",
    "/api/products/manager-career/reject/",
    { data: payload }
  );
}
