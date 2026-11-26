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

/**
 * 1. VITALS Tool Design System & Color Palette
 */
export const TOOL_STYLES = {
  google_slides: {
    color: "rgba(245, 158, 11, 0.9)", // Amber-500
    border: "rgba(217, 119, 6, 1)",   // Amber-600
    legend: "Google Slides",
  },
  google_docs: {
    color: "rgba(124, 58, 237, 0.9)", // Violet
    border: "rgba(91, 33, 182, 1)",
    legend: "Google Docs",
  },
  github: {
    color: "rgba(16, 185, 129, 0.9)", // Emerald
    border: "rgba(4, 120, 87, 1)",
    legend: "GitHub",
  },
};

/**
 * 2. Canvas Star Badge Overlay Plugin
 * Renders the small gold star badge above significant bars (matching the VITALS screenshots)
 */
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
        const boxWidth = Math.max(22, bar.width * 0.94);
        const boxHeight = boxPaddingY * 2 + lines.length * lineHeight;
        const boxX = bar.x - boxWidth / 2;
        const boxY = bar.y - boxHeight - 6;

        ctx.save();
        // Beige container box with amber border
        ctx.fillStyle = "#fffbeb";
        ctx.strokeStyle = "rgba(245, 158, 11, 0.45)";
        ctx.lineWidth = 1;
        ctx.fillRect(boxX, boxY, boxWidth, boxHeight);
        ctx.strokeRect(boxX, boxY, boxWidth, boxHeight);

        // Gold Star text
        ctx.fillStyle = "#f59e0b";
        ctx.font = "bold 13px sans-serif";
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

/**
 * 3. Base Chart.js Options matching VITALS team-dashboard
 */
export const percentFormat = (value) => `${(Number(value) * 100).toFixed(1).replace(/\.0$/, "")}%`;

export function formatTimelineBucket(bucketKey, mode) {
  const date = new Date(`${bucketKey}T00:00:00Z`);
  const options = mode === "month" ? { month: "short", year: "numeric" } : { month: "short", day: "numeric" };
  return `${mode === "week" ? "Week of " : ""}${date.toLocaleDateString(undefined, { ...options, timeZone: "UTC" })}`;
}

export function timelineMemberLabel(member, currentMemberId) {
  return `${member.name}${currentMemberId && member.id === currentMemberId ? " (You)" : ""}`;
}

export function calendarTimelineBuckets(bucketKeys, mode) {
  const sorted = [...new Set(bucketKeys)].sort();
  if (!sorted.length) return [];
  const cursor = new Date(`${sorted[0]}T00:00:00Z`);
  const end = new Date(`${sorted.at(-1)}T00:00:00Z`);
  if (!Number.isFinite(cursor.getTime()) || !Number.isFinite(end.getTime())) return sorted;
  const keys = [];
  while (cursor <= end) {
    if (keys.length === 5000) return sorted;
    keys.push(cursor.toISOString().slice(0, 10));
    if (mode === "month") cursor.setUTCMonth(cursor.getUTCMonth() + 1);
    else cursor.setUTCDate(cursor.getUTCDate() + (mode === "week" ? 7 : 1));
  }
  return keys;
}

export function buildMemberTimelinePanels(teamDatasets, memberValues, bucketKeys, mode, members) {
  const keys = calendarTimelineBuckets(bucketKeys, mode);
  const indices = new Map(bucketKeys.map((key, index) => [key, index]));
  const amount = (value) => (Number.isFinite(Number(value)) ? Math.max(0, Number(value)) : 0);
  const tools = teamDatasets.map((dataset) => ({
    dataset,
    tool: dataset.tool,
    label: dataset.label,
    backgroundColor: dataset.backgroundColor,
    borderColor: dataset.borderColor,
    total: (dataset.absoluteData || []).reduce((sum, value) => sum + amount(value), 0),
  }));
  let peak = 0;
  const panels = members.map((member) => ({
    ...member,
    datasets: tools.map(({ dataset, tool, total }) => {
      const values = memberValues[tool]?.[member.id] || [];
      const absoluteData = keys.map((key) => amount(values[indices.get(key)]));
      const data = absoluteData.map((value) => (total > 0 ? value / total : 0));
      for (const value of data) peak = Math.max(peak, value);
      return {
        ...dataset,
        absoluteData,
        data,
        starCounts: [],
        starDetails: [],
      };
    }),
  }));
  return {
    keys,
    labels: keys.map((key) => formatTimelineBucket(key, mode)),
    panels,
    tools,
    yMax: Math.max(0.02, Math.ceil(peak * 100) / 100),
  };
}

/**
 * 3b. MemberTimelinePanels (Small Multiples Grid from VITALS-beta fall2026)
 */
export function MemberTimelinePanels({ model, tools, excludedMemberIds = [], currentMemberId }) {
  const panels = (model?.panels || []).filter((m) => !excludedMemberIds.includes(m.id));
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    layout: { padding: { top: 8, right: 10 } },
    interaction: { mode: "nearest", intersect: false },
    scales: {
      x: {
        offset: true,
        ticks: { color: "#566171", maxRotation: 0, autoSkip: true, maxTicksLimit: 5, font: { size: 10 } },
        grid: { display: false },
      },
      y: {
        min: 0,
        max: model?.yMax || 0.1,
        ticks: { callback: percentFormat, count: 3, color: "#566171", font: { size: 10 } },
        grid: { color: "#edf0f3" },
      },
    },
    plugins: {
      legend: { display: false },
      datalabels: { display: false },
      tooltip: {
        backgroundColor: "#263342",
        padding: 10,
        callbacks: {
          label: (context) =>
            `${context.dataset.label}: ${Number(context.dataset.absoluteData?.[context.dataIndex] || 0).toLocaleString(undefined, { maximumFractionDigits: 1 })}`,
          afterLabel: (context) =>
            `${percentFormat(context.raw)} of this tool's team activity across the selected dates`,
        },
      },
    },
  };

  if (!panels.length) {
    return (
      <p className="py-12 text-center text-sm text-gray-500" role="status">
        Select at least one team member to view their timeline.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-gray-700" aria-label="Timeline tools">
        {(tools || []).map((t) => (
          <li key={t.tool} className="inline-flex items-center gap-2 min-w-0">
            <span
              aria-hidden="true"
              className="h-3 w-4 shrink-0 border"
              style={{ backgroundColor: t.backgroundColor, borderColor: t.borderColor }}
            />
            <span className="break-words text-xs text-slate-700">{t.label}</span>
          </li>
        ))}
      </ul>
      <p className="text-[11px] text-gray-500">Share of each tool&apos;s team activity over selected dates.</p>
      <p className="text-[11px] text-gray-500">
        All member panels share the same date range and scale. Team-level stars omitted from member-only panels.
      </p>
      <div className="grid grid-cols-1 min-[680px]:grid-cols-2 gap-x-7 gap-y-5 pt-2" aria-label="Individual timelines">
        {panels.map((member) => {
          const label = timelineMemberLabel(member, currentMemberId);
          return (
            <section key={member.id} aria-label={`${label} timeline`} className="min-w-0 border-t border-gray-200 pt-3">
              <h4 className="mb-1.5 text-xs font-semibold text-gray-800 break-words">{label}</h4>
              <div className="relative h-[170px] min-[680px]:h-[130px]">
                <Bar
                  data={{ labels: model.labels, datasets: member.datasets }}
                  options={options}
                  role="img"
                  aria-label={`${label} timeline`}
                />
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}

export const createGroupedBarOptions = (chartId, yTitle = "Contribution Proportion") => ({
  maintainAspectRatio: false,
  responsive: true,
  layout: { padding: { top: 40 } },
  scales: {
    x: {
      ticks: {
        color: "#374151",
        maxRotation: 0,
        minRotation: 0,
        font: { size: 11 },
      },
      grid: { display: false },
    },
    y: {
      beginAtZero: true,
      max: 1, // Normalized 0% - 100%
      ticks: {
        stepSize: 0.1,
        callback: (value) => `${Math.round(value * 100)}%`,
        color: "#64748b",
        font: { size: 10 },
      },
      title: {
        display: true,
        text: yTitle,
        color: "#64748b",
        font: { size: 11, weight: "500" },
      },
      grid: {
        color: "#f1f5f9",
      },
    },
  },
  plugins: {
    legend: {
      position: "top",
      labels: {
        boxWidth: 14,
        boxHeight: 14,
        color: "#1e293b",
        font: { size: 11, weight: "500" },
      },
    },
    tooltip: {
      backgroundColor: "#1e293b",
      titleFont: { size: 12, weight: "bold" },
      bodyFont: { size: 11 },
      padding: 10,
      callbacks: {
        label: (tooltipItem) => {
          const dataset = tooltipItem.dataset || {};
          const index = tooltipItem.dataIndex;
          const proportion = Number(dataset.data?.[index] || 0) * 100;
          const abs = dataset.absoluteData?.[index];
          const absText = abs !== undefined ? ` (${abs})` : "";
          return `${dataset.label}: ${proportion.toFixed(1)}%${absText}`;
        },
      },
    },
  },
});

/**
 * 4. Main Integrated Component: GoogleSlidesVisualizationSuite
 */
export default function GoogleSlidesVisualizationSuite({
  standardAnalyticsData,
  detailedAnalyticsData,
}) {
  const [activeTab, setActiveTab] = useState("equitable"); // "equitable" | "timeliness"
  const [slidesMetric, setSlidesMetric] = useState("sessions"); // "sessions" | "chars" | "slides" | "visual"
  const [isExperimentalEnabled, setIsExperimentalEnabled] = useState(false);
  const [showSlidesTool, setShowSlidesTool] = useState(true);
  const [granularity, setGranularity] = useState("day");
  const [showIndividualTimeline, setShowIndividualTimeline] = useState(false);
  const [excludedMemberIds, setExcludedMemberIds] = useState([]);

  // Roster profiles for individual timelines
  const timelineMembers = useMemo(
    () => [
      { id: "darsh", name: "Darsh Poddar" },
      { id: "alex", name: "Alexander Blander" },
      { id: "melina", name: "Melina Nguyen" },
      { id: "trang", name: "Trang Nguyen" },
      { id: "keshat", name: "Keshat Mehra" },
      { id: "ben", name: "Ben Wuggazer" },
      { id: "lucy", name: "Lucy Horkavy" },
    ],
    []
  );
  const currentMemberId = "trang";

  // Roster profiles
  const teamMembers = useMemo(() => {
    if (detailedAnalyticsData?.experimental_details?.contributor_detailed_activity) {
      return detailedAnalyticsData.experimental_details.contributor_detailed_activity;
    }
    return [
      { display_name: "Darsh Poddar", content_slide_sessions: 24, total_characters_changed: 1742, slides_touched: 4, visual_operations: 390 },
      { display_name: "Alexander Blander", content_slide_sessions: 18, total_characters_changed: 1045, slides_touched: 3, visual_operations: 140 },
      { display_name: "Melina Nguyen", content_slide_sessions: 16, total_characters_changed: 1060, slides_touched: 2, visual_operations: 211 },
      { display_name: "Trang Nguyen", content_slide_sessions: 12, total_characters_changed: 909, slides_touched: 3, visual_operations: 106 },
      { display_name: "Keshat Mehra", content_slide_sessions: 15, total_characters_changed: 295, slides_touched: 10, visual_operations: 14 },
      { display_name: "Ben Wuggazer", content_slide_sessions: 5, total_characters_changed: 110, slides_touched: 3, visual_operations: 6 },
      { display_name: "Lucy Horkavy", content_slide_sessions: 5, total_characters_changed: 0, slides_touched: 1, visual_operations: 12 },
    ];
  }, [detailedAnalyticsData]);

  // Labels for X-Axis
  const memberLabels = useMemo(() => teamMembers.map((m) => m.display_name), [teamMembers]);

  // Compute Work Distribution Dataset
  const workDistributionChartData = useMemo(() => {
    let rawValues = [];
    let metricLabel = "Sessions (API)";

    if (slidesMetric === "sessions") {
      metricLabel = "Sessions";
      rawValues = teamMembers.map((m) => m.content_slide_sessions || 0);
    } else if (slidesMetric === "chars") {
      metricLabel = "Characters Changed";
      rawValues = teamMembers.map((m) => m.total_characters_changed || 0);
    } else if (slidesMetric === "slides") {
      metricLabel = "Slides Touched";
      rawValues = teamMembers.map((m) => m.slides_touched || 0);
    } else if (slidesMetric === "visual") {
      metricLabel = "Visual & Styling";
      rawValues = teamMembers.map((m) => m.visual_operations || 0);
    }

    const total = rawValues.reduce((a, b) => a + b, 0) || 1;
    const proportions = rawValues.map((v) => v / total);

    // Star badges awarded to significant contributors
    const maxVal = Math.max(...rawValues);
    const starCounts = rawValues.map((v) => (v >= maxVal * 0.4 ? 1 : 0));

    return {
      labels: memberLabels,
      datasets: showSlidesTool
        ? [
            {
              label: `Google Slides (${metricLabel})`,
              data: proportions,
              absoluteData: rawValues,
              starCounts,
              backgroundColor: TOOL_STYLES.google_slides.color,
              borderColor: TOOL_STYLES.google_slides.border,
              borderWidth: 1.2,
              barPercentage: 0.85,
              categoryPercentage: 0.55,
              maxBarThickness: 44,
            },
          ]
        : [],
    };
  }, [teamMembers, memberLabels, slidesMetric, showSlidesTool]);

  // Timeliness Dynamic Granularity Calculation (Synchronized with authentic Dec 2025 presentation history)
  const timelinessChartData = useMemo(() => {
    const rawEvents = [
      { date: "2025-12-04", count: 17, valued: true, detail: "Dec 4: Deck initialization (Keshat, Darsh, Alex)" },
      { date: "2025-12-05", count: 35, valued: true, detail: "Dec 5: Architecture & UI wireframes (Alex, Trang)" },
      { date: "2025-12-06", count: 28, valued: true, detail: "Dec 6: Flow diagrams & layout styling (Melina, Keshat)" },
      { date: "2025-12-07", count: 27, valued: true, detail: "Dec 7: Team sprint, pipeline diagrams & review (Lucy, Ben, Darsh, Alex, Keshat)" },
      { date: "2025-12-09", count: 1, valued: true, detail: "Dec 9: Final rehearsal & dry run (Trang)" },
    ];

    const parseDateOnly = (val) => {
      const s = String(val || "");
      if (!s) return null;
      const normalized = s.includes("T") ? s : `${s}T00:00:00Z`;
      const d = new Date(normalized);
      return Number.isNaN(d.getTime()) ? null : d;
    };
    const toDateKey = (d) => {
      const y = d.getUTCFullYear();
      const m = String(d.getUTCMonth() + 1).padStart(2, "0");
      const day = String(d.getUTCDate()).padStart(2, "0");
      return `${y}-${m}-${day}`;
    };
    const startOfWeekUTC = (d) => {
      const day = d.getUTCDay();
      const delta = day === 0 ? -6 : 1 - day;
      const start = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
      start.setUTCDate(start.getUTCDate() + delta);
      return start;
    };
    const startOfMonthUTC = (d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1));

    const bucketForDate = (d) => {
      if (granularity === "week") return toDateKey(startOfWeekUTC(d));
      if (granularity === "month") return toDateKey(startOfMonthUTC(d));
      return toDateKey(d);
    };

    const formatBucketLabel = (key) => {
      const d = parseDateOnly(key);
      if (!d) return key;
      if (granularity === "week") {
        return `Week of ${d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" })}`;
      }
      if (granularity === "month") {
        return d.toLocaleDateString(undefined, { month: "short", year: "numeric", timeZone: "UTC" });
      }
      return d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
    };

    const bucketStats = {};
    const detailMap = {};

    rawEvents.forEach((ev) => {
      const d = parseDateOnly(ev.date);
      if (!d) return;
      const bucket = bucketForDate(d);
      if (!bucketStats[bucket]) {
        bucketStats[bucket] = { count: 0, marked: 0 };
      }
      bucketStats[bucket].count += ev.count;
      if (ev.valued) bucketStats[bucket].marked += 1;

      if (!detailMap[bucket]) detailMap[bucket] = [];
      detailMap[bucket].push(ev.detail);
    });

    const bucketKeys = Object.keys(bucketStats).sort(
      (a, b) => parseDateOnly(a) - parseDateOnly(b)
    );

    const labels = bucketKeys.map(formatBucketLabel);
    const sessionCounts = bucketKeys.map((k) => bucketStats[k].count);
    const totalSessions = sessionCounts.reduce((a, b) => a + b, 0) || 1;
    const proportions = sessionCounts.map((c) => c / totalSessions);
    const starCounts = bucketKeys.map((k) => bucketStats[k].marked);
    const starDetails = bucketKeys.map((k) => detailMap[k] || []);

    return {
      labels,
      datasets: [
        {
          label: "Google Slides (Sessions)",
          data: proportions,
          absoluteData: sessionCounts,
          starCounts,
          starDetails,
          backgroundColor: TOOL_STYLES.google_slides.color,
          borderColor: TOOL_STYLES.google_slides.border,
          borderWidth: 1.2,
          barPercentage: 0.85,
          categoryPercentage: 0.55,
          maxBarThickness: 44,
        },
      ],
    };
  }, [granularity]);

  // Member Timeline Small Multiples Events & Calculations (Synchronized with authentic Dec 2025 presentation history)
  const rawTimelineEvents = useMemo(
    () => [
      // Dec 4, 2025 (Thu)
      { date: "2025-12-04", tool: "google_slides", memberId: "keshat", count: 1, valued: true, detail: "Dec 4, 7:36 PM: Deck creation & initial slide templates" },
      { date: "2025-12-04", tool: "google_slides", memberId: "alex", count: 1, valued: false, detail: "Dec 4, 7:45 PM: Slide setup & structure review" },
      { date: "2025-12-04", tool: "google_slides", memberId: "darsh", count: 15, valued: true, detail: "Dec 4, 7:45 PM: Topic outlining & slide sections" },

      // Dec 5, 2025 (Fri)
      { date: "2025-12-05", tool: "google_slides", memberId: "alex", count: 16, valued: true, detail: "Dec 5, 12:16 PM: Architecture & system design slides" },
      { date: "2025-12-05", tool: "google_slides", memberId: "trang", count: 19, valued: true, detail: "Dec 5, 11:13 PM: UI wireframes & workflow slides" },

      // Dec 6, 2025 (Sat)
      { date: "2025-12-06", tool: "google_slides", memberId: "melina", count: 16, valued: true, detail: "Dec 6, 3:40 PM: Backend flow diagrams & speaker notes" },
      { date: "2025-12-06", tool: "google_slides", memberId: "keshat", count: 12, valued: true, detail: "Dec 6, 6:55 PM: Slide layout & typography formatting" },

      // Dec 7, 2025 (Sun)
      { date: "2025-12-07", tool: "google_slides", memberId: "lucy", count: 5, valued: true, detail: "Dec 7, 9:24 AM: Content review & slide validation" },
      { date: "2025-12-07", tool: "google_slides", memberId: "ben", count: 5, valued: true, detail: "Dec 7, 12:13 PM: Pipeline diagrams & implementation details" },
      { date: "2025-12-07", tool: "google_slides", memberId: "darsh", count: 11, valued: true, detail: "Dec 7: Collaborative team sprint & content integration" },
      { date: "2025-12-07", tool: "google_slides", memberId: "keshat", count: 3, valued: true, detail: "Dec 7: Slide styling & notes" },
      { date: "2025-12-07", tool: "google_slides", memberId: "alex", count: 3, valued: true, detail: "Dec 7: Technical specs review" },

      // Dec 9, 2025 (Tue)
      { date: "2025-12-09", tool: "google_slides", memberId: "trang", count: 1, valued: true, detail: "Dec 9, 8:31 PM: Final rehearsal polish & submission review" },
    ],
    []
  );

  const memberTimelineModel = useMemo(() => {
    const parseDateOnly = (val) => {
      const s = String(val || "");
      if (!s) return null;
      const normalized = s.includes("T") ? s : `${s}T00:00:00Z`;
      const d = new Date(normalized);
      return Number.isNaN(d.getTime()) ? null : d;
    };
    const toDateKey = (d) => {
      const y = d.getUTCFullYear();
      const m = String(d.getUTCMonth() + 1).padStart(2, "0");
      const day = String(d.getUTCDate()).padStart(2, "0");
      return `${y}-${m}-${day}`;
    };
    const startOfWeekUTC = (d) => {
      const day = d.getUTCDay();
      const delta = day === 0 ? -6 : 1 - day;
      const start = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
      start.setUTCDate(start.getUTCDate() + delta);
      return start;
    };
    const startOfMonthUTC = (d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1));

    const bucketForDate = (d) => {
      if (granularity === "week") return toDateKey(startOfWeekUTC(d));
      if (granularity === "month") return toDateKey(startOfMonthUTC(d));
      return toDateKey(d);
    };

    const rawBucketKeys = Array.from(
      new Set(rawTimelineEvents.map((ev) => bucketForDate(parseDateOnly(ev.date))).filter(Boolean))
    ).sort((a, b) => parseDateOnly(a) - parseDateOnly(b));

    const bucketKeys = calendarTimelineBuckets(rawBucketKeys, granularity);

    const teamDatasets = [
      {
        tool: "google_slides",
        label: "Google Slides",
        backgroundColor: TOOL_STYLES.google_slides.color,
        borderColor: TOOL_STYLES.google_slides.border,
        absoluteData: bucketKeys.map((key) =>
          rawTimelineEvents
            .filter((ev) => ev.tool === "google_slides" && bucketForDate(parseDateOnly(ev.date)) === key)
            .reduce((s, ev) => s + ev.count, 0)
        ),
      },
    ];

    const memberValues = {
      google_slides: {},
    };
    timelineMembers.forEach((m) => {
      memberValues.google_slides[m.id] = bucketKeys.map((key) =>
        rawTimelineEvents
          .filter((ev) => ev.tool === "google_slides" && ev.memberId === m.id && bucketForDate(parseDateOnly(ev.date)) === key)
          .reduce((s, ev) => s + ev.count, 0)
      );
    });

    return buildMemberTimelinePanels(teamDatasets, memberValues, bucketKeys, granularity, timelineMembers);
  }, [granularity, rawTimelineEvents, timelineMembers]);

  return (
    <div className="max-w-4xl mx-auto space-y-4 p-4 font-sans text-xs text-slate-800">
      {/* Step Title */}
      <h1 className="text-xl font-bold text-slate-900 tracking-tight">Step 3: Team Visualizations</h1>

      {/* Blue Callout Informational Box */}
      <div className="bg-blue-50/70 border-l-4 border-l-blue-600 border border-blue-200/80 rounded-r-lg p-3.5 space-y-2 text-slate-700">
        <p className="font-medium text-blue-900 text-xs">
          Our tool has generated visual summaries covering four dimensions of your team's collaborative process:
        </p>
        <ul className="space-y-1 pl-4 list-disc text-[11px] text-blue-950">
          <li><strong>Work distribution</strong> &ndash; the contributions made by team members (Who did what?)</li>
          <li><strong>Timeliness:</strong> the team's overall time management (When was work done?)</li>
          <li><strong>Mutual Support:</strong> the support team members offer each other (How did the team collaborate?)</li>
          <li><strong>Team experience:</strong> the team's overall sentiments (How did the team feel?)</li>
        </ul>
      </div>

      {/* Navigation Tabs */}
      <div className="flex border-b border-slate-200 text-xs font-medium">
        <button
          onClick={() => setActiveTab("equitable")}
          className={`py-2.5 px-6 border-b-2 transition ${
            activeTab === "equitable"
              ? "border-blue-600 bg-blue-50/40 text-blue-600 font-semibold"
              : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          Work Distribution
        </button>
        <button
          onClick={() => setActiveTab("timeliness")}
          className={`py-2.5 px-6 border-b-2 transition ${
            activeTab === "timeliness"
              ? "border-blue-600 bg-blue-50/40 text-blue-600 font-semibold"
              : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          Timeliness
        </button>
        <button className="py-2.5 px-6 border-b-2 border-transparent text-slate-400 cursor-not-allowed">
          Mutual Support
        </button>
        <button className="py-2.5 px-6 border-b-2 border-transparent text-slate-400 cursor-not-allowed">
          Experience Feeling
        </button>
      </div>

      {/* WORK DISTRIBUTION TAB */}
      {activeTab === "equitable" && (
        <div className="space-y-3">
          <div className="space-y-1">
            <h2 className="text-base font-bold text-slate-900">Work Distribution</h2>
            <p className="text-slate-600 leading-relaxed text-[11px]">
              This chart shows how work was divided among your team members. It estimates each person's contribution using activity in Google Slides, Google Docs, and GitHub.
            </p>
          </div>

          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4">
            {/* Display Filters */}
            <div>
              <h3 className="text-xs font-bold text-slate-800 mb-2">Display Filters</h3>
              <div className="grid grid-cols-3 gap-6 pt-1 pb-3 border-b border-slate-100">
                {/* Google Slides Filter Column */}
                <div className="space-y-1.5">
                  <label className="flex items-center gap-1.5 font-bold text-slate-800 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showSlidesTool}
                      onChange={(e) => setShowSlidesTool(e.target.checked)}
                      className="rounded text-amber-500"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-2.5 h-2.5 rounded bg-amber-500 inline-block"></span>
                      Google Slides
                    </span>
                  </label>
                  <div className="pl-5 space-y-1">
                    <div className="text-[9px] uppercase font-bold text-slate-400 tracking-wider">Metric</div>
                    <label className="flex items-center gap-1.5 text-slate-700 cursor-pointer">
                      <input
                        type="radio"
                        name="slides-metric"
                        value="sessions"
                        checked={slidesMetric === "sessions"}
                        onChange={() => setSlidesMetric("sessions")}
                      />
                      <span>Sessions</span>
                    </label>

                    {/* Experimental Granular Metrics */}
                    {isExperimentalEnabled && (
                      <div className="pt-1.5 space-y-1 border-t border-slate-100">
                        <div className="text-[9px] font-bold text-amber-600 uppercase">🔬 Experimental</div>
                        <label className="flex items-center gap-1.5 text-slate-700 cursor-pointer">
                          <input
                            type="radio"
                            name="slides-metric"
                            value="chars"
                            checked={slidesMetric === "chars"}
                            onChange={() => setSlidesMetric("chars")}
                          />
                          <span>Characters Changed</span>
                        </label>
                        <label className="flex items-center gap-1.5 text-slate-700 cursor-pointer">
                          <input
                            type="radio"
                            name="slides-metric"
                            value="slides"
                            checked={slidesMetric === "slides"}
                            onChange={() => setSlidesMetric("slides")}
                          />
                          <span>Slides Touched</span>
                        </label>
                        <label className="flex items-center gap-1.5 text-slate-700 cursor-pointer">
                          <input
                            type="radio"
                            name="slides-metric"
                            value="visual"
                            checked={slidesMetric === "visual"}
                            onChange={() => setSlidesMetric("visual")}
                          />
                          <span>Visual & Styling</span>
                        </label>
                      </div>
                    )}
                  </div>
                </div>

                {/* Google Docs Placeholder */}
                <div className="space-y-1.5 opacity-60">
                  <label className="flex items-center gap-1.5 font-bold text-slate-800">
                    <input type="checkbox" disabled className="rounded" />
                    <span>Google Docs</span>
                  </label>
                </div>

                {/* GitHub Placeholder */}
                <div className="space-y-1.5 opacity-60">
                  <label className="flex items-center gap-1.5 font-bold text-slate-800">
                    <input type="checkbox" disabled className="rounded" />
                    <span>GitHub</span>
                  </label>
                </div>
              </div>

              {/* Experimental Toggle Banner */}
              <div className="pt-3 flex items-center justify-between">
                <label className="flex items-center gap-2 text-slate-600 text-[11px] cursor-pointer">
                  <input type="checkbox" className="rounded text-blue-600" />
                  <span>Show co-attributed work</span>
                </label>

                <label className="flex items-center gap-2 text-amber-700 text-[11px] font-medium cursor-pointer bg-amber-50 px-2.5 py-1 rounded-md border border-amber-200">
                  <input
                    type="checkbox"
                    checked={isExperimentalEnabled}
                    onChange={(e) => {
                      setIsExperimentalEnabled(e.target.checked);
                      if (!e.target.checked && ["chars", "slides", "visual"].includes(slidesMetric)) {
                        setSlidesMetric("sessions");
                      }
                    }}
                    className="rounded text-amber-600"
                  />
                  <span>Enable Experimental Granular Slide Analytics</span>
                </label>
              </div>

              {/* Disclaimer Notice */}
              {isExperimentalEnabled && (
                <div className="mt-3 p-2.5 bg-amber-50/80 border border-amber-200 rounded-lg text-amber-900 text-[10.5px] leading-relaxed">
                  <span className="font-bold">⚠️ Experimental Feature (Option A Extraction):</span> Detailed slide-level character counts, visual asset edits, and slide touch attribution are extracted via client-side revision streaming. Since Google's internal streaming protocol may evolve, this feature is opt-in for deeper team reflection. Official Google APIs provide standard edit sessions by default.
                </div>
              )}
            </div>

            {/* Chart Area */}
            <div className="h-[280px]">
              <Bar
                data={workDistributionChartData}
                options={createGroupedBarOptions("work-distribution-chart", "Contribution Proportion")}
                plugins={[createStarOverlayPlugin("work-distribution-chart")]}
              />
            </div>
          </div>
        </div>
      )}

      {/* TIMELINESS TAB */}
      {activeTab === "timeliness" && (
        <div className="space-y-3">
          <div className="space-y-1">
            <h2 className="text-base font-bold text-slate-900">Timeliness</h2>
            <p className="text-slate-600 leading-relaxed text-[11px]">
              This chart shows a timeline of your team's work throughout your project. It estimates your team's activity using Google Slides, Google Docs, and GitHub.
            </p>
          </div>

          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4">
            <div className="flex items-center gap-6 text-[11px]">
              <span className="font-bold text-slate-700">Granularity:</span>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="granularity"
                  value="day"
                  checked={granularity === "day"}
                  onChange={() => setGranularity("day")}
                />
                <span>Day</span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="granularity"
                  value="week"
                  checked={granularity === "week"}
                  onChange={() => setGranularity("week")}
                />
                <span>Week</span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="granularity"
                  value="month"
                  checked={granularity === "month"}
                  onChange={() => setGranularity("month")}
                />
                <span>Month</span>
              </label>
            </div>

            {/* Individual Timeline Checkbox and Member Filter Row */}
            <div className="pt-3 border-t border-slate-100 space-y-2">
              <label className="flex items-center gap-2 text-slate-700 text-xs font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={showIndividualTimeline}
                  onChange={(e) => setShowIndividualTimeline(e.target.checked)}
                  className="rounded text-blue-600"
                />
                <span>Show individual timeline</span>
              </label>

              {showIndividualTimeline && (
                <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-2 border-t border-slate-100 text-xs">
                  {timelineMembers.map((member) => {
                    const isChecked = !excludedMemberIds.includes(member.id);
                    return (
                      <label key={member.id} className="flex items-center gap-1.5 text-slate-700 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={(e) => {
                            if (e.target.checked) {
                              setExcludedMemberIds((prev) => prev.filter((id) => id !== member.id));
                            } else {
                              setExcludedMemberIds((prev) => [...prev, member.id]);
                            }
                          }}
                          className="rounded text-blue-600"
                        />
                        <span>{timelineMemberLabel(member, currentMemberId)}</span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Timeliness Chart / Small Multiples Panels */}
            {showIndividualTimeline ? (
              <MemberTimelinePanels
                model={memberTimelineModel}
                tools={memberTimelineModel.tools}
                excludedMemberIds={excludedMemberIds}
                currentMemberId={currentMemberId}
              />
            ) : (
              <div className="h-[280px]">
                <Bar
                  data={timelinessChartData}
                  options={createGroupedBarOptions("timeliness-chart", "Share of team's activity")}
                  plugins={[createStarOverlayPlugin("timeliness-chart")]}
                />
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
