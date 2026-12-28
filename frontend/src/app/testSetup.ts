import "@testing-library/jest-dom/vitest";

// Recharts' ResponsiveContainer observes its parent size. jsdom does not
// provide ResizeObserver, so use a no-op observer for deterministic component
// tests that assert the chart's accessible wrapper and labels.
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class ResizeObserver {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
