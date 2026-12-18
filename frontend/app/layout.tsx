import type { Metadata, Viewport } from "next";
import "@fontsource-variable/public-sans/wght.css";
import "./globals.css";
import { Monitoring } from "@/components/Monitoring";
import { siteDescription, siteUrl } from "@/lib/site";

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: "CivicScope — GTA Housing Affordability Explorer",
  description: siteDescription,
  alternates: { canonical: "/" },
  icons: { icon: "/favicon.svg" },
  openGraph: {
    title: "CivicScope — GTA Housing Affordability Explorer",
    description: siteDescription,
    url: "/",
    siteName: "CivicScope",
    type: "website",
    locale: "en_CA"
  },
  twitter: {
    card: "summary_large_image",
    title: "CivicScope — GTA Housing Affordability Explorer",
    description: siteDescription
  }
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en-CA" suppressHydrationWarning>
      <head>
        {process.env.NEXT_PUBLIC_API_URL && (
          <link rel="preconnect" href={process.env.NEXT_PUBLIC_API_URL} crossOrigin="anonymous" />
        )}
        {/* Only choose the initial layout here. The dashboard validates the
            link before it uses a selection or requests any data. */}
        <script
          id="civicscope-initial-view"
          dangerouslySetInnerHTML={{
            __html: `(function(){
              var root=document.documentElement, params=new URLSearchParams(location.search);
              if(params.get("geoid")?.trim()) root.dataset.openingArea="";
              if(params.get("data")==="copy") root.dataset.openingCopy="";
              try{
                var t=localStorage.getItem("civicscope-theme");
                if(t==="dark"||(!t&&matchMedia("(prefers-color-scheme:dark)").matches)) root.classList.add("dark");
              }catch(e){}
            })()`,
          }}
        />
      </head>
      <body>{children}{process.env.VERCEL_ENV === "production" && <Monitoring />}</body>
    </html>
  );
}
