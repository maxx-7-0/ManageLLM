"use client";

import React from "react";
import { Input } from "@/components/ui/input";
import { Field, FieldLabel } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { getGlobalLitellmHeaderName, getProxyBaseUrl } from "@/components/networking";

export interface TempBudgetIncreaseValue {
  amount: number;
  expires_at: string;
}

export interface GatewayBudgetState {
  budgetFallbackModel: string;
  tempIncreaseAmount: string;
  tempIncreaseExpiresAt: string;
  softAlertThresholds: string;
}

export interface GatewayKeyPreset {
  id: string;
  name: string;
  description: string;
  max_budget: number | null;
  budget_duration: string | null;
  rpm_limit: number | null;
  budget_fallback_model: string | null;
  soft_alert_thresholds: number[];
}

export const EMPTY_GATEWAY_BUDGET_STATE: GatewayBudgetState = {
  budgetFallbackModel: "",
  tempIncreaseAmount: "",
  tempIncreaseExpiresAt: "",
  softAlertThresholds: "80, 100",
};

export function readGatewayBudgetStateFromMetadata(metadata: Record<string, unknown> | null | undefined): GatewayBudgetState {
  if (!metadata || typeof metadata !== "object") {
    return { ...EMPTY_GATEWAY_BUDGET_STATE };
  }
  const fallback = typeof metadata.budget_fallback_model === "string" ? metadata.budget_fallback_model : "";
  const tempRaw = metadata.temp_budget_increase as Record<string, unknown> | undefined;
  const amount =
    tempRaw && typeof tempRaw.amount === "number" && Number.isFinite(tempRaw.amount) ? String(tempRaw.amount) : "";
  const expiresAt = tempRaw && typeof tempRaw.expires_at === "string" ? tempRaw.expires_at : "";
  const thresholds = Array.isArray(metadata.soft_alert_thresholds)
    ? metadata.soft_alert_thresholds.filter((v) => typeof v === "number").join(", ")
    : "80, 100";

  return {
    budgetFallbackModel: fallback,
    tempIncreaseAmount: amount,
    tempIncreaseExpiresAt: expiresAt,
    softAlertThresholds: thresholds,
  };
}

export function mergeGatewayBudgetMetadata(
  baseMetadata: Record<string, unknown> | undefined,
  state: GatewayBudgetState,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...(baseMetadata ?? {}) };
  const trimmedFallback = state.budgetFallbackModel.trim();
  if (trimmedFallback) {
    next.budget_fallback_model = trimmedFallback;
  } else {
    delete next.budget_fallback_model;
  }

  const parsedAmount = Number(state.tempIncreaseAmount);
  const trimmedExpires = state.tempIncreaseExpiresAt.trim();
  if (Number.isFinite(parsedAmount) && parsedAmount > 0 && trimmedExpires) {
    next.temp_budget_increase = {
      amount: parsedAmount,
      expires_at: trimmedExpires,
    } satisfies TempBudgetIncreaseValue;
  } else {
    delete next.temp_budget_increase;
  }

  const parsedThresholds = state.softAlertThresholds
    .split(",")
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isFinite(n) && n > 0 && n <= 100);
  if (parsedThresholds.length > 0) {
    next.soft_alert_thresholds = Array.from(new Set(parsedThresholds)).sort((a, b) => a - b);
  } else {
    delete next.soft_alert_thresholds;
  }

  return next;
}

export async function fetchGatewayPresets(accessToken: string | null): Promise<GatewayKeyPreset[]> {
  if (!accessToken) return [];
  const baseUrl = getProxyBaseUrl();
  const url = baseUrl ? `${baseUrl}/custom-gateway/presets` : "/custom-gateway/presets";
  try {
    const response = await fetch(url, {
      method: "GET",
      headers: {
        [getGlobalLitellmHeaderName()]: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
    });
    if (!response.ok) return [];
    const data = await response.json();
    return Array.isArray(data?.presets) ? (data.presets as GatewayKeyPreset[]) : [];
  } catch {
    return [];
  }
}

interface GatewayBudgetControlsProps {
  value: GatewayBudgetState;
  onChange: (next: GatewayBudgetState) => void;
  presets?: GatewayKeyPreset[];
  onApplyPreset?: (preset: GatewayKeyPreset) => void;
}

export function GatewayBudgetControls({
  value,
  onChange,
  presets,
  onApplyPreset,
}: GatewayBudgetControlsProps) {
  return (
    <div className="space-y-4 rounded-lg border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-medium text-foreground">Budget Fallback &amp; Soft Alerts</p>
          <p className="text-xs text-muted-foreground">
            Automatically reroute to a fallback model on budget cap, grant temporary boosts, or tune alert thresholds.
          </p>
        </div>
        {presets && presets.length > 0 && onApplyPreset && (
          <div className="flex flex-wrap gap-1.5">
            {presets.map((preset) => (
              <Button
                key={preset.id}
                type="button"
                variant="outline"
                size="sm"
                title={preset.description}
                onClick={() => onApplyPreset(preset)}
              >
                Preset: {preset.name}
              </Button>
            ))}
          </div>
        )}
      </div>

      <Field>
        <FieldLabel>Budget Fallback Model Alias</FieldLabel>
        <Input
          value={value.budgetFallbackModel}
          onChange={(e) => onChange({ ...value, budgetFallbackModel: e.target.value })}
          placeholder="e.g. local-fallback (routed automatically when budget is exceeded)"
        />
      </Field>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field>
          <FieldLabel>Temporary Budget Increase ($)</FieldLabel>
          <Input
            type="number"
            min="0"
            step="any"
            value={value.tempIncreaseAmount}
            onChange={(e) => onChange({ ...value, tempIncreaseAmount: e.target.value })}
            placeholder="e.g. 25"
          />
        </Field>
        <Field>
          <FieldLabel>Temporary Increase Expires At (ISO-8601 UTC)</FieldLabel>
          <Input
            type="text"
            value={value.tempIncreaseExpiresAt}
            onChange={(e) => onChange({ ...value, tempIncreaseExpiresAt: e.target.value })}
            placeholder="e.g. 2026-12-31T23:59:59Z"
          />
        </Field>
      </div>

      <Field>
        <FieldLabel>Soft Alert Thresholds (%)</FieldLabel>
        <Input
          value={value.softAlertThresholds}
          onChange={(e) => onChange({ ...value, softAlertThresholds: e.target.value })}
          placeholder="80, 100"
        />
      </Field>
    </div>
  );
}
