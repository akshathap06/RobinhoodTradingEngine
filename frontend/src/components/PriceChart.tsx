import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  LineSeries,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import type { AnalysisResult } from "../api";

function ema(values: number[], span: number): (number | undefined)[] {
  const k = 2 / (span + 1);
  let prev: number | undefined;
  return values.map((v) => {
    prev = prev === undefined ? v : v * k + prev * (1 - k);
    return prev;
  });
}

export default function PriceChart({ result }: { result: AnalysisResult }) {
  const ref = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const chart = createChart(ref.current, {
      autoSize: true,
      layout: {
        background: { color: "transparent" },
        textColor: "#9aa0aa",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(255,255,255,0.04)" },
        horzLines: { color: "rgba(255,255,255,0.04)" },
      },
      rightPriceScale: { borderColor: "rgba(255,255,255,0.08)" },
      timeScale: { borderColor: "rgba(255,255,255,0.08)", timeVisible: false },
      crosshair: { mode: 1 },
    });
    chartRef.current = chart;

    const candles = chart.addSeries(CandlestickSeries, {
      upColor: "#22c55e",
      downColor: "#ef4444",
      borderUpColor: "#22c55e",
      borderDownColor: "#ef4444",
      wickUpColor: "#22c55e",
      wickDownColor: "#ef4444",
    });
    const data = result.candles.map((c) => ({
      time: c.time as UTCTimestamp,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));
    candles.setData(data);

    const closes = result.candles.map((c) => c.close);
    const times = result.candles.map((c) => c.time as UTCTimestamp);
    const addEma = (span: number, color: string) => {
      const s: ISeriesApi<"Line"> = chart.addSeries(LineSeries, {
        color,
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      s.setData(
        ema(closes, span)
          .map((v, i) => (v === undefined ? null : { time: times[i], value: v }))
          .filter(Boolean) as any
      );
    };
    if (closes.length > 20) addEma(20, "#3b82f6");
    if (closes.length > 50) addEma(50, "#f59e0b");

    const plan = result.synthesis?.plan;
    const line = (price: number | undefined, color: string, title: string) => {
      if (price === undefined || price === null) return;
      candles.createPriceLine({
        price,
        color,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title,
      });
    };
    if (plan && plan.action !== "hold") {
      line(plan.entry, "#e6e8ec", "Entry");
      line(plan.stop, "#ef4444", "Stop");
      line(plan.target, "#22c55e", "Target");
    }
    result.technicals?.support.slice(0, 2).forEach((p) => line(p, "#16a34a55", "S"));
    result.technicals?.resistance.slice(0, 2).forEach((p) => line(p, "#dc262655", "R"));

    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [result]);

  return <div ref={ref} className="h-[420px] w-full" />;
}
