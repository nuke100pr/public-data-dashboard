import * as echarts from "echarts/core";
import { BarChart, CustomChart, LineChart, ScatterChart } from "echarts/charts";
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, AriaComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([LineChart, BarChart, ScatterChart, CustomChart, GridComponent, TooltipComponent, LegendComponent,
  DataZoomComponent, MarkLineComponent, AriaComponent, CanvasRenderer]);

export const PALETTE = ["#1f6f5c", "#d9822b", "#3a6ea5", "#a23b72", "#6b8e23"];

export function EChart({ option, height = 360, label }: { option: echarts.EChartsCoreOption; height?: number; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts>();
  useEffect(() => {
    if (!ref.current) return;
    chart.current = echarts.init(ref.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(ref.current);
    return () => { ro.disconnect(); chart.current?.dispose(); };
  }, []);
  useEffect(() => {
    chart.current?.setOption({ aria: { enabled: true }, color: PALETTE, ...option }, true);
  }, [option]);
  return <div ref={ref} style={{ height }} role="img" aria-label={label} />;
}

export const rupeeAxis = {
  type: "value" as const,
  scale: true,
  name: "₹ / quintal",
  axisLabel: { formatter: (v: number) => `₹${v.toLocaleString("en-IN")}` },
};
