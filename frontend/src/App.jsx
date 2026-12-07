import React, { useEffect, useState } from "react";
import GoogleSlidesVisualizationSuite from "@docs/GoogleSlidesVisualizationSuite.jsx";

export default function App() {
  const [reflectionsData, setReflectionsData] = useState(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const teamId = (params.get("team_id") || "local-pipeline").trim();
    let cancelled = false;

    fetch(`/api/slides/reflections?team_id=${encodeURIComponent(teamId)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) {
          setReflectionsData(data);
        }
      })
      .catch(() => {
        // Fallback to built-in demo baseline if API is unavailable
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="bg-gray-50 min-h-screen">
      <GoogleSlidesVisualizationSuite
        reflectionsData={reflectionsData}
        detailedAnalyticsData={
          reflectionsData?.experimental_details
            ? { experimental_details: reflectionsData.experimental_details }
            : undefined
        }
        standardAnalyticsData={reflectionsData?.standard_analytics}
      />
    </div>
  );
}
