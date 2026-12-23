import { currencyMinorUnits, type ClaimInput } from "./api";

export function formatAmount(
  amountMinorUnits: number,
  currency: ClaimInput["currency"],
  locale?: string,
): string {
  const decimals = currencyMinorUnits[currency];
  const minorUnits = BigInt(amountMinorUnits);
  const divisor = 10n ** BigInt(decimals);
  const formatter = new Intl.NumberFormat(locale, {
    style: "currency",
    currency,
    currencyDisplay: "code",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  if (decimals === 0) return formatter.format(minorUnits);

  // The supported minor-unit range exceeds the precision of fractional doubles.
  // Localize the exact integer and fraction independently.
  const fraction = new Intl.NumberFormat(locale, {
    minimumIntegerDigits: decimals,
    useGrouping: false,
  }).format(minorUnits % divisor);
  return formatter.formatToParts(minorUnits / divisor)
    .map((part) => part.type === "fraction" ? fraction : part.value)
    .join("");
}
