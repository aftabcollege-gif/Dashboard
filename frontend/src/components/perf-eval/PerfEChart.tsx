"use client";

import React, { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { useBi } from "@/lib/context";

interface Props {
  option: echarts.EChartsOption | null;
  height?: number;
  onPointClick?: (params: any) => void;
}

export default function PerfEChart({ option, height = 270, onPointClick }: Props) {
  const { activeThemeTokens, activeThemeMode } = useBi();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const clickRef = useRef(onPointClick);
  clickRef.current = onPointClick;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el, activeThemeMode === "dark" ? "dark" : undefined, {
      renderer: "canvas",
    });
    instanceRef.current = chart;

    chart.on("click", (params) => {
      if (clickRef.current) clickRef.current(params);
    });

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.dispose();
      instanceRef.current = null;
    };
  }, [activeThemeMode]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || !option) return;
    const palette = activeThemeTokens?.chart_palette || [
      "#2563eb",
      "#0ea5e9",
      "#10b981",
      "#f59e0b",
      "#ef4444",
      "#8b5cf6",
      "#ec4899",
      "#14b8a6",
    ];
    const merged: echarts.EChartsOption = {
      backgroundColor: "transparent",
      color: palette,
      textStyle: {
        fontFamily: "Vazirmatn, Inter, sans-serif",
      },
      tooltip: {
        trigger: (option.series as any)?.[0]?.type === "pie" || (option.series as any)?.[0]?.type === "radar" ? "item" : "axis",
        confine: true,
        ...(option.tooltip as any),
      },
      ...option,
    };
    chart.setOption(merged, { notMerge: true, lazyUpdate: false });
  }, [option, activeThemeTokens]);

  return (
    <div
      ref={containerRef}
      style={{ width: "100%", height: `${height}px`, direction: "ltr" }}
      className="select-none"
    />
  );
}
