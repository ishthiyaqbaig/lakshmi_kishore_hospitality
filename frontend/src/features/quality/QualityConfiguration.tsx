import { QualitySettings } from "./QualitySettings";
import { QualityFeedback } from "./QualityFeedback";

export function QualityConfiguration({feedback=false}:{feedback?:boolean}) { return feedback ? <QualityFeedback/> : <QualitySettings/>; }
