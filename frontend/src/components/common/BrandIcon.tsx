"use client";

import React from "react";

export default function BrandIcon({ className = "w-5 h-5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <rect x="8" y="8" width="21" height="18" rx="5" fill="currentColor" fillOpacity="0.95" />
      <rect x="35" y="8" width="21" height="28" rx="5" fill="currentColor" fillOpacity="0.82" />
      <rect x="8" y="32" width="21" height="24" rx="5" fill="currentColor" fillOpacity="0.78" />
      <rect x="35" y="42" width="21" height="14" rx="5" fill="currentColor" fillOpacity="0.95" />
      <path d="M41 27V18M45.5 29V15M50 27V21" stroke="#1e40af" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}
