/** Application entry point. */

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';

import { App } from './App';
import { I18nProvider } from './lib/i18n';
import { ThemeProvider, applyStoredTheme } from './lib/theme';
import { ViewModeProvider } from './lib/viewMode';
import './index.css';

const container = document.getElementById('root');
if (!container) {
  throw new Error('Root element #root was not found in index.html');
}

// Before the first paint, not in an effect. React renders after paint, so
// deciding the theme inside a component shows every dark-mode user a white flash
// on each reload.
applyStoredTheme();

createRoot(container).render(
  <StrictMode>
    <BrowserRouter>
      <ThemeProvider>
        <ViewModeProvider>
          <I18nProvider>
            <App />
          </I18nProvider>
        </ViewModeProvider>
      </ThemeProvider>
    </BrowserRouter>
  </StrictMode>,
);
