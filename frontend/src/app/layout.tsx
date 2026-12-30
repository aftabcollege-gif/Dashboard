import type { Metadata, Viewport } from "next";
import "./globals.css";
import { BiProvider } from "@/lib/context";

export const metadata: Metadata = {
  title: "مدیریت داشبوردهای سازمان — Enterprise Dashboard Management",
  description: "مدیریت یکپارچه داشبوردهای سازمان، چارت سازمانی پویا، تحلیل فرآیندها، RBAC و انبار داده",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" dir="ltr">
      <body>
        <BiProvider>{children}</BiProvider>
      </body>
    </html>
  );
}
