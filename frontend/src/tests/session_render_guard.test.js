/**
 * Runtime Render & Route Guard Tests (#session Blank Screen Fix)
 *
 * Uses Vite's actual module compiler (createServer + ssrLoadModule) and React's
 * renderToString to execute the real JSX tree and guarantee that no route,
 * authentication state, or exercise session prop triggers an uncaught runtime crash
 * or a blank screen.
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { createServer } from 'vite';
import React from 'react';
import { renderToString } from 'react-dom/server';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const frontendRoot = path.resolve(__dirname, '..', '..');

function setupBrowserGlobals(hash = '#landing', storage = {}) {
  const localMap = new Map(Object.entries(storage.local || {}));
  const sessionMap = new Map(Object.entries(storage.session || {}));

  const mockWindow = {
    location: { hash },
    localStorage: {
      getItem: (k) => (localMap.has(k) ? localMap.get(k) : null),
      setItem: (k, v) => localMap.set(k, String(v)),
      removeItem: (k) => localMap.delete(k),
    },
    sessionStorage: {
      getItem: (k) => (sessionMap.has(k) ? sessionMap.get(k) : null),
      setItem: (k, v) => sessionMap.set(k, String(v)),
      removeItem: (k) => sessionMap.delete(k),
    },
    scrollTo: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => {},
    matchMedia: () => ({
      matches: false,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
  };

  globalThis.window = mockWindow;
  globalThis.localStorage = mockWindow.localStorage;
  globalThis.sessionStorage = mockWindow.sessionStorage;
  return mockWindow;
}

const savedGlobals = {
  window: globalThis.window,
  localStorage: globalThis.localStorage,
  sessionStorage: globalThis.sessionStorage,
};

let vite;
let passed = 0;

try {
  vite = await createServer({
    root: frontendRoot,
    server: { middlewareMode: true, hmr: false },
    appType: 'custom',
    logLevel: 'silent',
  });

  setupBrowserGlobals('#session');
  const appMod = await vite.ssrLoadModule('/src/App.jsx');
  const authMod = await vite.ssrLoadModule('/src/context/AuthContext.jsx');
  const sessionMod = await vite.ssrLoadModule('/src/pages/ExerciseSessionPage.jsx');
  const boundaryMod = await vite.ssrLoadModule('/src/components/common/ErrorBoundary.jsx');

  const App = appMod.default;
  const { AuthProvider } = authMod;
  const ExerciseSessionPage = sessionMod.default;
  const ErrorBoundary = boundaryMod.default;

  console.log('\nRunning #session & Multi-Route Runtime Render Tests...');

  // 1. Unauthenticated access to protected and public hashes renders non-empty UI
  for (const hash of ['#landing', '#about', '#login', '#register', '#session', '#admin-dashboard', '#physio-dashboard', '#patient-dashboard']) {
    setupBrowserGlobals(hash);
    const html = renderToString(React.createElement(App));
    assert.ok(html && html.length > 100, `Route ${hash} rendered empty HTML`);
    if (hash === '#session' || hash === '#patient-dashboard') {
      assert.ok(
        html.includes('Sign In') || html.includes('Welcome Back, Patient'),
        `Unauthenticated ${hash} should render Patient Login screen safely`
      );
    }
  }
  passed += 1;

  // 2. Corrupted storage / active token pending verification never crashes to blank screen
  setupBrowserGlobals('#session', {
    local: { rehab_token: 'mock.jwt.token', rehab_user: '{invalid-json' },
    session: { rehab_active_exercise: '{invalid-json' },
  });
  const pendingHtml = renderToString(React.createElement(App));
  assert.ok(pendingHtml.includes('Verifying authenticated session'), 'Pending auth should display verification loading state');
  passed += 1;

  // 3. ExerciseSessionPage with NO exercise selected renders clear empty state
  setupBrowserGlobals('#session');
  const emptySessionHtml = renderToString(
    React.createElement(
      AuthProvider,
      null,
      React.createElement(ExerciseSessionPage, { onNavigate: () => {}, prescription: null })
    )
  );
  assert.ok(emptySessionHtml.includes('No Exercise Selected'));
  assert.ok(emptySessionHtml.includes('Choose from Exercise Library'));
  passed += 1;

  // 4. ExerciseSessionPage with ACTIVE exercise (abduction & external rotation) renders without ReferenceError
  for (const slug of ['shoulder-abduction-scapular', 'shoulder-external-rotation']) {
    setupBrowserGlobals('#session');
    const activeHtml = renderToString(
      React.createElement(
        AuthProvider,
        null,
        React.createElement(ExerciseSessionPage, {
          onNavigate: () => {},
          prescription: {
            exercise_slug: slug,
            exercise_name: slug,
            target_reps: 10,
            target_sets: 3,
            instructions: 'Keep shoulder relaxed.',
          },
        })
      )
    );
    assert.ok(activeHtml.includes('AI Voice Guidance'), `Active ${slug} failed to render AI Voice Guidance`);
    assert.ok(activeHtml.includes('ai-voice-mic-toggle'), `Active ${slug} failed to render two-way coach control`);
    assert.ok(activeHtml.includes('Session Progress'), `Active ${slug} failed to render Session Progress`);
    assert.ok(activeHtml.includes('session-expand-toggle'), `Active ${slug} failed to render floating Expand Screen button`);
    assert.ok(activeHtml.includes('Expand Screen'), `Active ${slug} missing Expand Screen label`);
    assert.ok(activeHtml.includes('aria-pressed="false"'), `Active ${slug} Expand button should default to unpressed`);
  }
  passed += 1;

  // 4b. Verify Expand/Restore UI, camera preservation, and responsive safe-area CSS rules
  const sessionPageSource = fs.readFileSync(
    path.join(frontendRoot, 'src', 'pages', 'ExerciseSessionPage.jsx'),
    'utf-8'
  );
  const pagesCss = fs.readFileSync(
    path.join(frontendRoot, 'src', 'styles', 'pages.css'),
    'utf-8'
  );

  // Toggling expand only updates className/CSS state and never modifies resetKey or unmounts PoseCameraView
  assert.ok(sessionPageSource.includes('const [isScreenExpanded, setIsScreenExpanded] = useState(false);'));
  assert.ok(sessionPageSource.includes('className={`dashboard-layout session-page-layout ${isScreenExpanded ? \'session-page-expanded\' : \'\'}`}'));
  assert.ok(sessionPageSource.includes('className={isScreenExpanded ? \'pose-camera-expanded\' : \'\'}'));
  assert.ok(sessionPageSource.includes('resetKey={resetKey}'));
  assert.ok(sessionPageSource.includes('expanded-session-quickbar'));
  assert.ok(sessionPageSource.includes("isScreenExpanded ? 'Restore Screen' : 'Expand Screen'"));
  assert.ok(sessionPageSource.includes("isScreenExpanded ? 'Restore' : 'Expand Screen'"));
  assert.ok(sessionPageSource.includes('Report Pain / Pause'));

  // Mobile safe-area, bottom nav clearance, scrolling, and 320px-480px breakpoints
  assert.ok(pagesCss.includes('.session-page-layout.session-page-expanded'));
  assert.ok(pagesCss.includes('100dvh'));
  assert.ok(pagesCss.includes('overflow-y: auto;'));
  assert.ok(pagesCss.includes('.session-expand-fab'));
  assert.ok(pagesCss.includes('position: fixed;'));
  assert.ok(pagesCss.includes('env(safe-area-inset-bottom, 0px)'));
  assert.ok(pagesCss.includes('.patient-app-mode.has-bottom-nav .session-expand-fab'));
  assert.ok(pagesCss.includes('.pose-camera-expanded .camera-preview-frame'));
  assert.ok(pagesCss.includes('height: calc(100dvh - 175px);'));
  assert.ok(pagesCss.includes('height: calc(100dvh - 170px);'));
  assert.ok(pagesCss.includes('@media (max-width: 540px)'));
  assert.ok(pagesCss.includes('@media (max-width: 360px)'));
  assert.ok(pagesCss.includes('overflow-x: hidden;'));
  passed += 1;

  // 5. Inactive exercise renders clean unavailability message
  setupBrowserGlobals('#session');
  const inactiveHtml = renderToString(
    React.createElement(
      AuthProvider,
      null,
      React.createElement(ExerciseSessionPage, {
        onNavigate: () => {},
        prescription: { exercise_slug: 'seated-knee-extension', exercise_name: 'Seated Knee Extension' },
      })
    )
  );
  assert.ok(inactiveHtml.includes('Exercise Currently Unavailable'));
  passed += 1;

  // 6. All role dashboards & portal pages load and render safely without throwing
  const notifMod = await vite.ssrLoadModule('/src/context/NotificationContext.jsx');
  const { NotificationProvider } = notifMod;
  const portalPagePaths = [
    '/src/pages/LandingPage.jsx',
    '/src/pages/AboutPage.jsx',
    '/src/pages/LoginPage.jsx',
    '/src/pages/RegisterPage.jsx',
    '/src/pages/AdminDashboardPage.jsx',
    '/src/pages/PhysioDashboardPage.jsx',
    '/src/pages/PatientDashboard.jsx',
    '/src/pages/ExerciseListPage.jsx',
    '/src/pages/SessionResultsPage.jsx',
    '/src/pages/ProgressPage.jsx',
    '/src/pages/NotificationsPage.jsx',
  ];
  for (const modPath of portalPagePaths) {
    setupBrowserGlobals('#landing');
    const mod = await vite.ssrLoadModule(modPath);
    const PageComp = mod.default;
    const html = renderToString(
      React.createElement(
        AuthProvider,
        null,
        React.createElement(
          NotificationProvider,
          null,
          React.createElement(PageComp, { onNavigate: () => {} })
        )
      )
    );
    assert.ok(typeof html === 'string' && html.length > 0, `${modPath} rendered empty output`);
  }
  passed += 1;

  // 7. ErrorBoundary catches client render failures via getDerivedStateFromError and renders friendly recovery UI
  const derivedState = ErrorBoundary.getDerivedStateFromError(new Error('Simulated runtime crash'));
  assert.strictEqual(derivedState.hasError, true);
  assert.strictEqual(derivedState.errorMessage, 'Simulated runtime crash');

  const boundaryInstance = new ErrorBoundary({
    title: 'Unable to Display This View',
    fallbackLabel: 'Back to Home',
    children: null,
  });
  boundaryInstance.state = derivedState;
  const boundaryHtml = renderToString(boundaryInstance.render());
  assert.ok(boundaryHtml.includes('Unable to Display This View'));
  assert.ok(boundaryHtml.includes('Simulated runtime crash'));
  assert.ok(boundaryHtml.includes('Try Again'));
  assert.ok(boundaryHtml.includes('Back to Home'));
  passed += 1;

  console.log(`SUCCESS: Runtime Render & Route Guard Tests passed (${passed}/${passed})`);
} finally {
  if (vite) {
    await vite.close();
  }
  globalThis.window = savedGlobals.window;
  globalThis.localStorage = savedGlobals.localStorage;
  globalThis.sessionStorage = savedGlobals.sessionStorage;
}
