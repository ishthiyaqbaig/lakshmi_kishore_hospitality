import { Link, useSearchParams } from "react-router-dom";
import { QualityMeasurements } from "./QualityMeasurements";
import { QualityConfiguration } from "./QualityConfiguration";
import { QualityOverview } from "./QualityOverview";
import { qualityTabs, qualityTabSearch } from "./qualityFilters";

export function QualityWorkspace() {
  const [search] = useSearchParams();
  const resource = search.get("q_resource");
  return <div className="space-y-4">
    <nav aria-label="Quality sections" className="flex flex-wrap gap-2">
      {qualityTabs.map(tab => {
        const active = tab.resource ? resource === tab.resource : !resource && (search.get("tab") ?? "Overview") === tab.label;
        return <Link key={tab.label} to={`?${qualityTabSearch(search.toString(), tab.label)}`}
          aria-current={active ? "page" : undefined}
          className={`rounded-lg border px-4 py-2 text-sm font-medium focus-visible:ring-2 ${active ? "bg-teal-700 text-white" : "bg-background text-foreground hover:bg-accent"}`}>
          {tab.label}
        </Link>;
      })}
    </nav>
    {search.get("tab") === "Measurements" ? <QualityMeasurements /> : search.get("tab") === "Configuration" ? <QualityConfiguration /> : search.get("tab") === "Feedback" ? <QualityConfiguration key="feedback" feedback /> : <QualityOverview />}
  </div>;
}
