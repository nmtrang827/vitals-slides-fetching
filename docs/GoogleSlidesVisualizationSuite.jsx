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

export const createGroupedBarOptions = (chartId, yTitle = "Contribution Proportion", onStarHover = null) => ({
  maintainAspectRatio: false,
  responsive: true,
  layout: { padding: { top: 78 } },
  onHover: onStarHover
    ? (event, _elements, chart) => onStarHover(event, chart)
    : undefined,
  scales: {
    x: {
      ticks: {
        color: "#374151",
        maxRotation: 0,
        minRotation: 0,
      },
      grid: { display: false },
    },
    y: {
      beginAtZero: true,
      max: 1, // Normalized 0% - 100%
      ticks: {
        callback: (value) => `${Math.round(value * 100)}%`,
      },
      title: {
        display: true,
        text: yTitle,
      },
    },
  },
  plugins: {
    legend: {
      position: "top",
      labels: {
        boxWidth: 16,
        color: "#374151",
      },
    },
    tooltip: {
      backgroundColor: "#1F2937",
      titleFont: { size: 14 },
      bodyFont: { size: 12 },
      callbacks: {
        title: (tooltipItems) => tooltipItems?.[0]?.label || "",
        label: (tooltipItem) => {
          const dataset = tooltipItem.dataset || {};
          const index = tooltipItem.dataIndex;
          const proportion = Number(dataset.data?.[index] || 0) * 100;
          const abs = dataset.absoluteData?.[index];
          const absText = abs !== undefined ? ` (${abs})` : "";
          return `${dataset.label} Proportion: ${proportion.toFixed(1)}%${absText}`;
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
  reflectionsData,
}) {
  const [activeTab, setActiveTab] = useState("equitable"); // "equitable" | "timeliness"
  const [slidesMetric, setSlidesMetric] = useState("sessions"); // "sessions" | "chars" | "slides" | "visual"
  const [isExperimentalEnabled, setIsExperimentalEnabled] = useState(false);
  const [showSlidesTool, setShowSlidesTool] = useState(true);
  const [showDocsWork, setShowDocsWork] = useState(false);
  const [docsMetricWork, setDocsMetricWork] = useState("characters");
  const [showGithubWork, setShowGithubWork] = useState(false);
  const [githubMetricWork, setGithubMetricWork] = useState("commits");
  const [showSlidesTime, setShowSlidesTime] = useState(true);
  const [showDocsTime, setShowDocsTime] = useState(false);
  const [showGithubTime, setShowGithubTime] = useState(false);
  const [granularity, setGranularity] = useState("day");
  const [showIndividualTimeline, setShowIndividualTimeline] = useState(false);
  const [excludedMemberIds, setExcludedMemberIds] = useState([]);
  const [equitableStarTip, setEquitableStarTip] = useState(null);
  const [timelinessStarTip, setTimelinessStarTip] = useState(null);

  const makeStarHoverHandler = (setter) => (event, chart) => {
    const e = event?.native || event;
    const x = e?.offsetX;
    const y = e?.offsetY;
    if (typeof x !== "number" || typeof y !== "number") {
      setter(null);
      return;
    }
    const hit = (chart?.$starHitboxes || []).find(
      (box) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom
    );
    if (!hit) {
      setter(null);
      return;
    }
    setter({ ...hit, x: x + 14, y: y + 14 });
  };

  const isLiveReflections = Boolean(
    reflectionsData &&
      !reflectionsData.notice &&
      (reflectionsData.timeline?.length > 0 || Object.keys(reflectionsData.summary || {}).length > 0)
  );

  // Roster profiles for individual timelines
  const timelineMembers = useMemo(() => {
    if (isLiveReflections && reflectionsData.timeline?.length) {
      return reflectionsData.timeline.map((entry) => ({
        id: entry.author,
        name: entry.author,
      }));
    }
    return [
      { id: "darsh", name: "Darsh Poddar" },
      { id: "alex", name: "Alexander Blander" },
      { id: "melina", name: "Melina Nguyen" },
      { id: "trang", name: "Trang Nguyen" },
      { id: "keshat", name: "Keshat Mehra" },
      { id: "ben", name: "Ben Wuggazer" },
      { id: "lucy", name: "Lucy Horkavy" },
    ];
  }, [isLiveReflections, reflectionsData]);
  const currentMemberId = isLiveReflections ? "" : "trang";

  // Roster profiles
  const teamMembers = useMemo(() => {
    const expContribs =
      detailedAnalyticsData?.experimental_details?.contributor_detailed_activity ||
      reflectionsData?.experimental_details?.contributor_detailed_activity;

    if (Array.isArray(expContribs) && expContribs.length > 0) {
      return expContribs.map((m) => {
        const actions = m.actions_recorded || {};
        const visualSum =
          typeof m.visual_operations === "number"
            ? m.visual_operations
            : ["create", "transform", "update_props", "style_text", "replace_image", "create_table", "group", "reparent_or_order", "apply_layout", "delete"]
                .reduce((acc, k) => acc + (actions[k] || 0), 0);
        return {
          ...m,
          content_slide_sessions: m.content_slide_sessions || 0,
          total_characters_changed:
            m.total_characters_changed ?? (m.chars_added || 0) + (m.chars_removed_adjusted || 0),
          slides_touched:
            m.slides_touched_count ??
            (Array.isArray(m.slides_touched) ? m.slides_touched.length : m.slides_touched || 0),
          visual_operations: visualSum,
        };
      });
    }

    if (isLiveReflections && reflectionsData?.summary) {
      return Object.entries(reflectionsData.summary).map(([name, s]) => ({
        display_name: name,
        content_slide_sessions: s.sessions || 0,
        total_characters_changed: s.char_count || 0,
        slides_touched: Array.isArray(s.slides_touched)
          ? s.slides_touched.length
          : s.slides_touched || 0,
        visual_operations: s.visual_operations || 0,
      }));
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
  }, [detailedAnalyticsData, reflectionsData, isLiveReflections]);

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
      rawValues = teamMembers.map(
        (m) => m.total_characters_changed ?? (m.chars_added || 0) + (m.chars_removed_adjusted || 0)
      );
    } else if (slidesMetric === "slides") {
      metricLabel = "Slides Touched";
      rawValues = teamMembers.map((m) =>
        m.slides_touched_count ??
        (Array.isArray(m.slides_touched) ? m.slides_touched.length : m.slides_touched || 0)
      );
    } else if (slidesMetric === "visual") {
      metricLabel = "Visual & Styling";
      rawValues = teamMembers.map((m) => m.visual_operations || 0);
    }

    const total = rawValues.reduce((a, b) => a + b, 0) || 1;
    const proportions = rawValues.map((v) => v / total);

    // Star badges awarded to significant contributors
    const maxVal = Math.max(0, ...rawValues);
    const starCounts = rawValues.map((v) => (maxVal > 0 && v >= maxVal * 0.4 ? 1 : 0));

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
              barPercentage: 0.94,
              categoryPercentage: 0.56,
              maxBarThickness: 44,
            },
          ]
        : [],
    };
  }, [teamMembers, memberLabels, slidesMetric, showSlidesTool]);

  // Member Timeline Small Multiples Events & Calculations
  const rawTimelineEvents = useMemo(() => {
    if (isLiveReflections && reflectionsData.timeline?.length) {
      const liveEvents = [];
      reflectionsData.timeline.forEach((entry) => {
        (entry.contributions || []).forEach((c) => {
          const date = c.date || String(c.ts || "").slice(0, 10);
          if (!date) return;
          const msg = c.titles?.[0]?.message || `${c.editCount || 0} active slide edit sessions`;
          liveEvents.push({
            date,
            tool: "google_slides",
            memberId: entry.author,
            count: c.editCount || 0,
            valued: Boolean(c.valued),
            detail: `${entry.author}: ${msg}`,
          });
        });
      });
      return liveEvents;
    }

    return [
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
    ];
  }, [isLiveReflections, reflectionsData]);

  // Timeliness Dynamic Granularity Calculation
  const timelinessChartData = useMemo(() => {
    const rawEvents = isLiveReflections
      ? rawTimelineEvents.map((ev) => ({
          date: ev.date,
          count: ev.count,
          valued: ev.valued,
          detail: ev.detail,
        }))
      : [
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
      datasets: showSlidesTime
        ? [
            {
              label: "Google Slides (Sessions)",
              data: proportions,
              absoluteData: sessionCounts,
              starCounts,
              starDetails,
              backgroundColor: TOOL_STYLES.google_slides.color,
              borderColor: TOOL_STYLES.google_slides.border,
              borderWidth: 1.2,
              barPercentage: 0.94,
              categoryPercentage: 0.56,
              maxBarThickness: 44,
            },
          ]
        : [],
    };
  }, [granularity, isLiveReflections, rawTimelineEvents, showSlidesTime]);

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
    <div className="p-4 md:p-8 max-w-6xl mx-auto space-y-6 text-gray-800">
      {/* Step Title */}
      <h1 className="text-2xl font-bold text-gray-900 tracking-tight">Step 3: Team Visualizations</h1>

      {/* Blue Callout Informational Box */}
      <div className="bg-blue-50 border-l-4 border-l-blue-600 border border-blue-200 rounded-md p-4 text-sm text-blue-900">
        <p className="font-medium">
          Our tool has generated visual summaries covering four dimensions of your team&rsquo;s collaborative process:
        </p>
        <ul className="mt-2 list-disc list-inside text-sm space-y-1 text-blue-900">
          <li><strong>Work distribution</strong> &ndash; the contributions made by team members (Who did what?)</li>
          <li><strong>Timeliness:</strong> the team&rsquo;s overall time management (When was work done?)</li>
          <li><strong>Mutual Support:</strong> the support team members offer each other (How did the team collaborate?)</li>
          <li><strong>Team experience:</strong> the team&rsquo;s overall sentiments (How did the team feel?)</li>
        </ul>
      </div>

      {/* Navigation Tabs Bar */}
      <div className="border-b border-gray-200">
        <nav className="flex space-x-2" aria-label="Visualization tabs">
          <button
            onClick={() => setActiveTab("equitable")}
            className={`px-5 py-2.5 text-sm font-medium border-b-2 transition cursor-pointer ${
              activeTab === "equitable"
                ? "border-blue-500 bg-blue-50 text-blue-700"
                : "border-transparent text-gray-600 hover:border-gray-300 hover:text-gray-800"
            }`}
          >
            Work Distribution
          </button>
          <button
            onClick={() => setActiveTab("timeliness")}
            className={`px-5 py-2.5 text-sm font-medium border-b-2 transition cursor-pointer ${
              activeTab === "timeliness"
                ? "border-blue-500 bg-blue-50 text-blue-700"
                : "border-transparent text-gray-600 hover:border-gray-300 hover:text-gray-800"
            }`}
          >
            Timeliness
          </button>
          <button
            type="button"
            className="px-5 py-2.5 text-sm font-medium border-b-2 border-transparent text-gray-400 cursor-not-allowed"
          >
            Mutual Support
          </button>
          <button
            type="button"
            className="px-5 py-2.5 text-sm font-medium border-b-2 border-transparent text-gray-400 cursor-not-allowed"
          >
            Experience Feeling
          </button>
        </nav>
      </div>

      {/* WORK DISTRIBUTION TAB */}
      {activeTab === "equitable" && (
        <div className="space-y-4">
          <div>
            <h3 className="text-xl font-semibold text-gray-800 mb-2">Work Distribution</h3>
            <p className="text-sm text-gray-600 mb-2 leading-relaxed">
              This chart shows how work was divided among your team members. It estimates each person&apos;s contribution using activity in Google Slides, Google Docs, and GitHub. A healthy team usually has a balanced workload. That doesn&apos;t always mean everyone contributes the same amount; it means the workload is divided in a way that works for your team.
            </p>
            <p className="text-sm text-gray-600 mb-4 leading-relaxed">
              Keep in mind that these metrics only capture work that happened in Google Slides, Google Docs, and GitHub, so some important contributions (such as planning, meetings, debugging together, or helping teammates) may not be reflected in the chart. Different tasks also take different amounts of effort, so use this chart as a starting point for discussion rather than a measure of overall contribution.
            </p>
          </div>

          <div className="p-6 rounded-lg w-full max-w-6xl mx-auto bg-white shadow-md space-y-4">
            {/* Display Filters */}
            <div className="border border-gray-200 rounded-lg p-4 bg-gray-50">
              <p className="text-sm font-semibold text-gray-700 mb-3">Display Filters</p>

              <div className="grid gap-4 md:grid-cols-3">
                {/* Tool 1: Google Slides Card */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showSlidesTool}
                      onChange={(e) => setShowSlidesTool(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-amber-500"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-amber-500 inline-block border border-amber-600"></span>
                      Google Slides
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                        <input
                          type="radio"
                          name="slides-metric"
                          value="sessions"
                          checked={slidesMetric === "sessions"}
                          onChange={() => setSlidesMetric("sessions")}
                          className="h-4 w-4 border-gray-300 text-amber-500"
                        />
                        <span>Sessions</span>
                      </label>

                      {isExperimentalEnabled && (
                        <div className="pt-2 border-t border-gray-100 space-y-2">
                          <span className="text-[10px] font-bold text-amber-600 uppercase tracking-wider block">
                            🔬 Experimental
                          </span>
                          <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                            <input
                              type="radio"
                              name="slides-metric"
                              value="chars"
                              checked={slidesMetric === "chars"}
                              onChange={() => setSlidesMetric("chars")}
                              className="h-4 w-4 border-gray-300 text-amber-500"
                            />
                            <span>Characters</span>
                          </label>
                          <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                            <input
                              type="radio"
                              name="slides-metric"
                              value="slides"
                              checked={slidesMetric === "slides"}
                              onChange={() => setSlidesMetric("slides")}
                              className="h-4 w-4 border-gray-300 text-amber-500"
                            />
                            <span>Slides Touched</span>
                          </label>
                          <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                            <input
                              type="radio"
                              name="slides-metric"
                              value="visual"
                              checked={slidesMetric === "visual"}
                              onChange={() => setSlidesMetric("visual")}
                              className="h-4 w-4 border-gray-300 text-amber-500"
                            />
                            <span>Visual &amp; Styling</span>
                          </label>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Tool 2: Google Docs Card */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showDocsWork}
                      onChange={(e) => setShowDocsWork(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-purple-600"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-purple-600 inline-block border border-purple-700"></span>
                      Google Docs
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                        <input
                          type="radio"
                          name="gdocs-metric"
                          value="characters"
                          checked={docsMetricWork === "characters"}
                          onChange={() => setDocsMetricWork("characters")}
                          className="h-4 w-4 border-gray-300 text-purple-600"
                        />
                        <span>Characters</span>
                      </label>
                      <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                        <input
                          type="radio"
                          name="gdocs-metric"
                          value="edits"
                          checked={docsMetricWork === "edits"}
                          onChange={() => setDocsMetricWork("edits")}
                          className="h-4 w-4 border-gray-300 text-purple-600"
                        />
                        <span>Edits</span>
                      </label>
                    </div>
                  </div>
                </div>

                {/* Tool 3: GitHub Card */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showGithubWork}
                      onChange={(e) => setShowGithubWork(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-emerald-500"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-emerald-500 inline-block border border-emerald-600"></span>
                      GitHub
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                        <input
                          type="radio"
                          name="github-metric"
                          value="lines"
                          checked={githubMetricWork === "lines"}
                          onChange={() => setGithubMetricWork("lines")}
                          className="h-4 w-4 border-gray-300 text-emerald-500"
                        />
                        <span>Lines of Code</span>
                      </label>
                      <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                        <input
                          type="radio"
                          name="github-metric"
                          value="commits"
                          checked={githubMetricWork === "commits"}
                          onChange={() => setGithubMetricWork("commits")}
                          className="h-4 w-4 border-gray-300 text-emerald-500"
                        />
                        <span>Commits</span>
                      </label>
                    </div>
                  </div>
                </div>
              </div>

              {/* Bottom Checkbox Rows */}
              <div className="pt-3 border-t border-gray-200 mt-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                <label className="flex items-center gap-2 text-gray-600 cursor-pointer">
                  <input type="checkbox" className="h-4 w-4 rounded border-gray-300 text-blue-600" />
                  <span>Show co-attributed work</span>
                </label>

                <label className="flex items-center gap-2 text-amber-800 bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-md font-medium cursor-pointer">
                  <input
                    type="checkbox"
                    checked={isExperimentalEnabled}
                    onChange={(e) => {
                      setIsExperimentalEnabled(e.target.checked);
                      if (!e.target.checked && ["chars", "slides", "visual"].includes(slidesMetric)) {
                        setSlidesMetric("sessions");
                      }
                    }}
                    className="h-4 w-4 rounded border-amber-300 text-amber-600"
                  />
                  <span>Enable Experimental Granular Slide Analytics</span>
                </label>
              </div>

              {/* Disclaimer Notice */}
              {isExperimentalEnabled && (
                <div className="mt-3 p-3 bg-amber-50 border border-amber-200 rounded-md text-xs text-amber-900 leading-relaxed space-y-1">
                  <p>
                    <strong>⚠️ Experimental Feature (Option A Extraction):</strong>{" "}
                    Detailed slide-level character counts, visual asset edits, and slide touch attribution are extracted via client-side revision streaming. Since Google&apos;s internal streaming protocol may evolve, this feature is opt-in for deeper team reflection. Official Google APIs provide standard edit sessions by default.
                  </p>
                  {isLiveReflections &&
                    !(
                      detailedAnalyticsData?.experimental_details?.contributor_detailed_activity?.length ||
                      reflectionsData?.experimental_details?.contributor_detailed_activity?.length
                    ) && (
                      <p className="font-medium text-amber-800">
                        No client-side changelog has been uploaded for this deck yet—sync via the Chrome Extension or click &ldquo;Upload Changelog JSON&rdquo; above to populate Characters, Slides Touched, and Visual &amp; Styling.
                      </p>
                    )}
                </div>
              )}
            </div>

            {/* Chart Area */}
            <div className="w-full h-[460px] relative" onMouseLeave={() => setEquitableStarTip(null)}>
              <Bar
                data={workDistributionChartData}
                options={createGroupedBarOptions(
                  "work-distribution-chart",
                  "Contribution Proportion",
                  makeStarHoverHandler(setEquitableStarTip)
                )}
                plugins={[createStarOverlayPlugin("work-distribution-chart")]}
              />
              {equitableStarTip && (
                <div
                  className="absolute z-20 bg-gray-900 text-white text-xs rounded-md shadow-lg p-3 max-w-sm pointer-events-none"
                  style={{ left: equitableStarTip.x, top: equitableStarTip.y }}
                >
                  <p className="font-semibold mb-1">{equitableStarTip.label} • {equitableStarTip.datasetLabel}</p>
                  <p className="text-gray-300 mb-1">Marked contributions: {equitableStarTip.totalStars}</p>
                  {(equitableStarTip.details || []).slice(0, 5).map((line, i) => (
                    <p key={i} className="text-gray-200">{line}</p>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TIMELINESS TAB */}
      {activeTab === "timeliness" && (
        <div className="space-y-4">
          <div>
            <h3 className="text-xl font-semibold text-gray-800 mb-2">Timeliness</h3>
            <p className="text-sm text-gray-600 mb-2 leading-relaxed">
              This chart shows a timeline of your team&apos;s work throughout your project. It estimates your team&apos;s activity using Google Slides, Google Docs, and GitHub. A healthy team usually starts work early and makes steady progress over time rather than doing most of the work right before the deadline.
            </p>
            <p className="text-sm text-gray-600 mb-4 leading-relaxed">
              Keep in mind that some important contributions (such as planning, meetings, or offline work) may not be reflected in the chart. Different projects and milestones may also have different work patterns, so use this chart as a starting point for discussion rather than a measure of your team&apos;s productivity.
            </p>
          </div>

          <div className="p-6 rounded-lg w-full max-w-6xl mx-auto bg-white shadow-md space-y-4">
            {/* Display Filters with Granularity */}
            <div className="border border-gray-200 rounded-lg p-4 bg-gray-50">
              <p className="text-sm font-semibold text-gray-700 mb-3">Display Filters</p>

              <div className="grid gap-4 md:grid-cols-4">
                {/* Google Slides */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showSlidesTime}
                      onChange={(e) => setShowSlidesTime(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-amber-500"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-amber-500 inline-block border border-amber-600"></span>
                      Google Slides
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700">
                        <input
                          type="radio"
                          name="slides-metric-time"
                          value="sessions"
                          checked
                          readOnly
                          className="h-4 w-4 border-gray-300 text-amber-500"
                        />
                        <span>Sessions</span>
                      </label>
                    </div>
                  </div>
                </div>

                {/* Google Docs */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showDocsTime}
                      onChange={(e) => setShowDocsTime(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-purple-600"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-purple-600 inline-block border border-purple-700"></span>
                      Google Docs
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700">
                        <input
                          type="radio"
                          name="gdocs-metric-time"
                          value="characters"
                          checked
                          readOnly
                          className="h-4 w-4 border-gray-300 text-purple-600"
                        />
                        <span>Characters</span>
                      </label>
                    </div>
                  </div>
                </div>

                {/* GitHub */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-3">
                  <label className="flex items-center gap-2 text-sm font-medium text-gray-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showGithubTime}
                      onChange={(e) => setShowGithubTime(e.target.checked)}
                      className="h-4 w-4 rounded border-gray-300 text-emerald-500"
                    />
                    <span className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-emerald-500 inline-block border border-emerald-600"></span>
                      GitHub
                    </span>
                  </label>
                  <div>
                    <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Metric</label>
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-gray-700">
                        <input
                          type="radio"
                          name="github-metric-time"
                          value="commits"
                          checked
                          readOnly
                          className="h-4 w-4 border-gray-300 text-emerald-500"
                        />
                        <span>Commits</span>
                      </label>
                    </div>
                  </div>
                </div>

                {/* Granularity Card */}
                <div className="rounded-md border border-gray-200 bg-white p-3 space-y-2">
                  <label className="block text-xs font-medium uppercase tracking-wide text-gray-500 mb-1">Granularity</label>
                  <div className="space-y-2">
                    <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                      <input
                        type="radio"
                        name="granularity"
                        value="day"
                        checked={granularity === "day"}
                        onChange={() => setGranularity("day")}
                        className="h-4 w-4 border-gray-300"
                      />
                      <span>Day</span>
                    </label>
                    <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                      <input
                        type="radio"
                        name="granularity"
                        value="week"
                        checked={granularity === "week"}
                        onChange={() => setGranularity("week")}
                        className="h-4 w-4 border-gray-300"
                      />
                      <span>Week</span>
                    </label>
                    <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
                      <input
                        type="radio"
                        name="granularity"
                        value="month"
                        checked={granularity === "month"}
                        onChange={() => setGranularity("month")}
                        className="h-4 w-4 border-gray-300"
                      />
                      <span>Month</span>
                    </label>
                  </div>
                </div>
              </div>

              {/* Individual Timeline Checkbox and Member Filter Row */}
              <div className="pt-3 border-t border-gray-200 mt-3 text-xs">
                <label className="flex items-center gap-2 text-gray-600 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={showIndividualTimeline}
                    onChange={(e) => setShowIndividualTimeline(e.target.checked)}
                    className="h-4 w-4 rounded border-gray-300 text-blue-600"
                  />
                  <span className="font-medium text-gray-700">Show individual timeline</span>
                </label>

                {showIndividualTimeline && (
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-3 mt-3" role="group" aria-label="Team members to compare">
                    {timelineMembers.map((member) => {
                      const isChecked = !excludedMemberIds.includes(member.id);
                      return (
                        <label key={member.id} className="flex items-center gap-1.5 text-gray-700 cursor-pointer">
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
                            className="h-4 w-4 rounded border-gray-300 text-blue-600"
                          />
                          <span>{timelineMemberLabel(member, currentMemberId)}</span>
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>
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
              <div className="w-full h-[500px] relative" onMouseLeave={() => setTimelinessStarTip(null)}>
                <Bar
                  data={timelinessChartData}
                  options={createGroupedBarOptions(
                    "timeliness-chart",
                    "Share of team's activity",
                    makeStarHoverHandler(setTimelinessStarTip)
                  )}
                  plugins={[createStarOverlayPlugin("timeliness-chart")]}
                />
                {timelinessStarTip && (
                  <div
                    className="absolute z-20 bg-gray-900 text-white text-xs rounded-md shadow-lg p-3 max-w-sm pointer-events-none"
                    style={{ left: timelinessStarTip.x, top: timelinessStarTip.y }}
                  >
                    <p className="font-semibold mb-1">{timelinessStarTip.label} • {timelinessStarTip.datasetLabel}</p>
                    <p className="text-gray-300 mb-1">Marked contributions: {timelinessStarTip.totalStars}</p>
                    {(timelinessStarTip.details || []).slice(0, 5).map((line, i) => (
                      <p key={i} className="text-gray-200">{line}</p>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
