import type { Metadata } from "next";
import { Instrument_Sans, Source_Code_Pro, Wix_Madefor_Display } from "next/font/google";
import "./globals.css";

const wix = Wix_Madefor_Display({
  variable: "--font-wix",
  subsets: ["latin"],
  weight: ["700"],
});

const instrument = Instrument_Sans({
  variable: "--font-instrument",
  subsets: ["latin"],
  weight: ["400", "500", "600"],
});

const source = Source_Code_Pro({
  variable: "--font-source",
  subsets: ["latin"],
  weight: ["500"],
});

export const metadata: Metadata = {
  title: "Food Finder",
  description: "Find Bengaluru restaurants from the catalog.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${wix.variable} ${instrument.variable} ${source.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-page-bg text-ink">{children}</body>
    </html>
  );
}
