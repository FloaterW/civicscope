// Only the public origin is used for canonical links, sitemaps and report footers.
export function publicOrigin(value?: string): string {
  const fallback = "https://civicscope-gold.vercel.app";
  if (!value?.trim()) return fallback;
  const url = new URL(value);
  if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
    throw new Error("NEXT_PUBLIC_SITE_URL must be a public HTTPS origin without credentials, path, query or hash.");
  }
  return url.origin;
}

export const siteUrl = publicOrigin(process.env.NEXT_PUBLIC_SITE_URL);
export const siteDescription = "Compare rents, affordability, housing construction and transit across 25 Greater Toronto Area municipalities and 1,338 census tracts. Explore historical trends and download area reports.";
