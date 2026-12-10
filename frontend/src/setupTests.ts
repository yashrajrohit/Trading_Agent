import "@testing-library/jest-dom";

// Polyfill ResizeObserver for Recharts ResponsiveContainer inside jsdom
class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as any).ResizeObserver = MockResizeObserver;

