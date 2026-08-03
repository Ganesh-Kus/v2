import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import App from './App.tsx';
import './index.css';

// Guard against DataCloneError in Performance.measure in dev sandbox
if (typeof window !== 'undefined' && window.performance && window.performance.measure) {
  const origMeasure = window.performance.measure.bind(window.performance);
  window.performance.measure = function (name: string, startOrOptions?: any, endMark?: string) {
    try {
      return origMeasure(name, startOrOptions, endMark);
    } catch {
      return undefined as any;
    }
  };
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

