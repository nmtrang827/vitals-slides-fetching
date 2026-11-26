import React, { useMemo, useState } from "react";
import { Bar } from "react-chartjs-2";
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  Title,
  Tooltip,
  Legend,
} from "chart.js";

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend);

// 1. Tool Styles (Google Slides Amber alongside Docs & GitHub)
export const TOOL_STYLES = {
  google_slides: {
    color: "rgba(245, 158, 11, 0.9)", // amber-500
    border: "rgba(217, 119, 6, 1)",   // amber-600
    legend: "Google Slides",
  },
  google_docs: {
    color: "rgba(124, 58, 237, 0.9)", // violet
    border: "rgba(91, 33, 182, 1)",
    legend: "Google Docs",
  },
  github: {
    color: "rgba(16, 185, 129, 0.9)", // emerald
    border: "rgba(4, 120, 87, 1)",
    legend: "GitHub",
  },
};

// 2. Chart.js Star Badge Overlay Plugin
export const createStarOverlayPlugin = (chartId) => ({
  id: `${chartId}-starOverlay`,
  afterDatasetsDraw(chart) {
    const { ctx } = chart;
    const boxes = [];
    chart.data.datasets.forEach((dataset, datasetIndex) => {
      const meta = chart.getDatasetMeta(datasetIndex);
      if (!meta || meta.hidden) return;

      meta.data.forEach((bar, barIndex) => {
        const rawCount = dataset.starCounts?.[barIndex] ?? 0;
        const count = Math.max(0, Math.round(Number(rawCount) || 0));
        if (!count) return;

        const lines = count > 5 ? [`★ x ${count}`] : Array.from({ length: count }, () => "★");
        const lineHeight = 14;
        const boxPaddingY = 2;
        const boxWidth = Math.max(20, bar.width * 0.94);
        const boxHeight = boxPaddingY * 2 + lines.length * lineHeight;
        const boxX = bar.x - boxWidth / 2;
        const boxY = bar.y - boxHeight - 6;

        ctx.save();
        ctx.strokeStyle = "rgba(245, 158, 11, 0.35)";
        ctx.lineWidth = 1;
        ctx.strokeRect(boxX, boxY, boxWidth, boxHeight);
        ctx.fillStyle = "#f59e0b";
        ctx.font = "bold 14px sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        lines.forEach((line, lineIndex) => {
          ctx.fillText(line, bar.x, boxY + boxPaddingY + lineIndex * lineHeight);
        });
        ctx.restore();

        boxes.push({
          left: boxX,
          top: boxY,
          right: boxX + boxWidth,
          bottom: boxY + boxHeight,
          chartId,
          datasetLabel: dataset.label,
          label: chart.data.labels?.[barIndex] || "",
          details: dataset.starDetails?.[barIndex] || [],
          totalStars: count,
        });
      });
    });
    chart.$starHitboxes = boxes;
  },
});

// 3. Drop-in React Component for Team Dashboard
export default function GoogleSlidesWorkDistribution({ detailedAnalyticsData }) {
  const [metric, setMetric] = useState("sessions"); // "sessions" | "chars" | "slides"
  const [hoveredStar, setHoveredStar] = useState(null);

  const contributors = detailedAnalyticsData?.experimental_details?.contributor_detailed_activity || [];

  const labels = useMemo(() => contributors.map((c) => c.display_name), [contributors]);

  // Compute metric values & proportions
  const { proportions, absolutes, starCounts, starDetails } = useMemo(() => {
    let rawValues = [];
    if (metric === "sessions") {
      rawValues = contributors.map((c) => c.content_slide_sessions + (c.speaker_notes_sessions || 0));
    } else if (metric === "chars") {
      rawValues = contributors.map((c) => Math.max(0, c.chars_added || 0));
    } else {
      rawValues = contributors.map((c) => c.slides_touched_count || (c.slides_touched || []).length);
    }

    const total = rawValues.reduce((sum, v) => sum + v, 0);
    const props = rawValues.map((v) => (total > 0 ? v / total : 0));

    // Stars on prominent contributors (>= 10% share or key slide leadership)
    const stars = rawValues.map((v, i) => (props[i] >= 0.10 ? 1 : 0));
    const details = contributors.map((c) => [
      `Active Slides: ${(c.slides_touched || []).join(", ") || "Deck overview"}`,
      `Chars: +${c.chars_added || 0} / -${c.chars_removed_adjusted || 0}`,
    ]);

    return {
      proportions: props,
      absolutes: rawValues,
      starCounts: stars,
      starDetails: details,
    };
  }, [contributors, metric]);

  const metricLabel = metric === "sessions" ? "Sessions" : metric === "chars" ? "Characters Changed" : "Slides Touched";

  const chartData = {
    labels,
    datasets: [
      {
        label: `${TOOL_STYLES.google_slides.legend} (${metricLabel})`,
        tool: "google_slides",
        data: proportions,
        absoluteData: absolutes,
        starCounts,
        starDetails,
        backgroundColor: TOOL_STYLES.google_slides.color,
        borderColor: TOOL_STYLES.google_slides.border,
        borderWidth: 1.2,
        barPercentage: 0.94,
        categoryPercentage: 0.56,
        maxBarThickness: 44,
      },
    ],
  };

  const chartOptions = {
    maintainAspectRatio: false,
    responsive: true,
    layout: { padding: { top: 78 } },
    onHover: (event, _activeElements, chart) => {
      const hitboxes = chart.$starHitboxes || [];
      const canvasPos = chart.canvas.getBoundingClientRect();
      const x = event.x;
      const y = event.y;
      const hit = hitboxes.find((box) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom);
      if (hit) {
        setHoveredStar({
          ...hit,
          screenX: canvasPos.left + hit.left,
          screenY: canvasPos.top + hit.top,
        });
      } else {
        setHoveredStar(null);
      }
    },
    scales: {
      x: {
        ticks: { color: "#374151" },
        grid: { display: false },
      },
      y: {
        beginAtZero: true,
        max: 1,
        ticks: {
          callback: (value) => `${Math.round(value * 100)}%`,
        },
        title: {
          display: true,
          text: "Contribution Proportion",
        },
      },
    },
    plugins: {
      legend: {
        position: "top",
        labels: { boxWidth: 16, color: "#374151" },
      },
      tooltip: {
        backgroundColor: "#1F2937",
        titleFont: { size: 14 },
        bodyFont: { size: 12 },
        callbacks: {
          label: (item) => {
            const prop = (Number(item.raw) * 100).toFixed(1);
            const abs = item.dataset.absoluteData?.[item.dataIndex] ?? 0;
            return `${item.dataset.label}: ${prop}% (${abs} ${metricLabel.toLowerCase()})`;
          },
        },
      },
    },
  };

  const starPlugin = useMemo(() => createStarOverlayPlugin("slides-equitable"), []);

  return (
    <div className="bg-white shadow-md rounded-lg p-6 w-full max-w-6xl mx-auto space-y-4">
      {/* Metric Selector Controls */}
      <div className="bg-gray-50 border rounded-lg p-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="w-3 h-3 rounded-full bg-amber-500 inline-block ring-2 ring-amber-200"></span>
          <span className="font-semibold text-gray-800 text-sm">Google Slides Filters</span>
        </div>

        <div className="flex items-center gap-4 text-xs">
          <span className="text-gray-500 font-medium">Metric:</span>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="radio"
              name="slides-metric"
              value="sessions"
              checked={metric === "sessions"}
              onChange={() => setMetric("sessions")}
              className="text-amber-500"
            />
            <span>Sessions</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="radio"
              name="slides-metric"
              value="chars"
              checked={metric === "chars"}
              onChange={() => setMetric("chars")}
              className="text-amber-500"
            />
            <span>Characters</span>
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="radio"
              name="slides-metric"
              value="slides"
              checked={metric === "slides"}
              onChange={() => setMetric("slides")}
              className="text-amber-500"
            />
            <span>Slides Touched</span>
          </label>
        </div>
      </div>

      {/* Chart Canvas */}
      <div className="w-full h-[460px] relative">
        <Bar data={chartData} options={chartOptions} plugins={[starPlugin]} />

        {/* Hovered Star Detail Tooltip */}
        {hoveredStar && (
          <div
            className="absolute z-20 bg-gray-900 text-white text-xs rounded-md shadow-lg p-3 max-w-sm pointer-events-none"
            style={{ left: hoveredStar.left, top: hoveredStar.top - 60 }}
          >
            <p className="font-semibold mb-1">{hoveredStar.label} — Key Contributor</p>
            {hoveredStar.details.map((d, i) => (
              <p key={i} className="text-gray-300 text-[11px]">{d}</p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
