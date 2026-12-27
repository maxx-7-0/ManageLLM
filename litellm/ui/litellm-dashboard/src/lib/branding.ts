export const DEFAULT_GATEWAY_BRAND_NAME = "ManageLLM";

export const GATEWAY_BRAND_NAME: string =
  (process.env.NEXT_PUBLIC_GATEWAY_BRAND_NAME || process.env.GATEWAY_BRAND_NAME || DEFAULT_GATEWAY_BRAND_NAME).trim() ||
  DEFAULT_GATEWAY_BRAND_NAME;

export const GATEWAY_LOGO_URL: string | null =
  (process.env.NEXT_PUBLIC_GATEWAY_LOGO_URL || process.env.GATEWAY_LOGO_URL || "").trim() || null;
