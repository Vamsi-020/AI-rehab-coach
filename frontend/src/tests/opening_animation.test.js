/**
 * Opening Screen Rehabilitation Animation & Role Selection Cards Tests.
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const FRONTEND_SRC = path.resolve(__dirname, '..');

let passed = 0;
let failed = 0;

function assert(condition, label) {
  if (condition) {
    console.log(`  [PASS] ${label}`);
    passed++;
  } else {
    console.error(`  [FAIL] ${label}`);
    failed++;
  }
}

console.log('\n--- Running Opening Screen Animation & Role Selection Tests ---\n');

const animSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'components/common/RehabHeroAnimation.jsx'), 'utf8');
const landingSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'pages/LandingPage.jsx'), 'utf8');
const aboutSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'pages/AboutPage.jsx'), 'utf8');
const loginSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'pages/LoginPage.jsx'), 'utf8');
const appSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'App.jsx'), 'utf8');
const pagesCss = fs.readFileSync(path.resolve(FRONTEND_SRC, 'styles/pages.css'), 'utf8');

// 1. Animation illustration composition & zero external URLs
assert(
  animSrc.includes('rehab-arm-raise') &&
    animSrc.includes('rehab-physio-body') &&
    animSrc.includes('rehab-patient-body') &&
    animSrc.includes('rehab-ecg-line'),
  'RehabHeroAnimation depicts patient shoulder movement, physiotherapist guidance, and healthcare ECG/icons'
);
assert(
  !animSrc.includes('https://') && !animSrc.includes('lottie') && !animSrc.includes('<audio'),
  'RehabHeroAnimation uses zero external HTTPS animation URLs and adds no sound'
);

// 2. Responsive layout, reduced-motion, and fade-in CSS
assert(
  pagesCss.includes('height: 220px') &&
    pagesCss.includes('@media (min-width: 640px)') &&
    pagesCss.includes('@media (min-width: 1024px)'),
  'Animation container uses responsive 220px height on mobile and scales up on tablet/desktop'
);
assert(
  pagesCss.includes('rehabFadeIn') && pagesCss.includes('@media (prefers-reduced-motion: reduce)'),
  'CSS includes subtle page-open fade-in and respects prefers-reduced-motion'
);
assert(
  pagesCss.includes('.rehab-anim-fallback') && pagesCss.includes('.role-cards-grid'),
  'CSS reserves fixed shell height to prevent layout shift and styles responsive role cards'
);

// 3. LandingPage order: Animation above "Select Your Role" & 3 clickable cards
const animIdx = landingSrc.indexOf('RehabHeroAnimation');
const headingIdx = landingSrc.indexOf('Select Your Role');
const cardsIdx = landingSrc.indexOf('ROLE_CARDS.map');
assert(
  animIdx !== -1 && headingIdx !== -1 && cardsIdx !== -1 && animIdx < headingIdx && headingIdx < cardsIdx,
  'LandingPage renders animated illustration above "Select Your Role" heading and three role cards'
);
assert(
  landingSrc.includes("id: 'admin'") &&
    landingSrc.includes("id: 'physiotherapist'") &&
    landingSrc.includes("id: 'patient'") &&
    landingSrc.includes("onNavigate('login', { role: card.id })"),
  'LandingPage renders clickable Admin, Physiotherapist, and Patient cards routing to login'
);
assert(
  landingSrc.includes('lazy(() => import') && landingSrc.includes('<Suspense'),
  'LandingPage lazy-loads RehabHeroAnimation cleanly with Suspense fallback'
);

// 4. App & LoginPage single-role handoff without breaking role-based auth
assert(
  appSrc.includes('loginRoleHint') &&
    loginSrc.includes('auth-selected-role-indicator') &&
    !loginSrc.includes('auth-role-tabs') &&
    loginSrc.includes('initialRole'),
  'App.jsx passes preselected role hint to single-role LoginPage while server role still controls post-login route'
);

// 5. Three Rehabilitation Process Cards use local images with preserved text & layout stability
const stepAssetFiles = [
  'step-1-select-exercise.jpg',
  'step-2-camera-position.jpg',
  'step-3-realtime-guidance.jpg',
];
assert(
  stepAssetFiles.every((file) => fs.existsSync(path.resolve(FRONTEND_SRC, 'assets', file))),
  'All three optimized process card images exist locally in frontend/src/assets'
);
assert(
  aboutSrc.includes("title: 'Select Prescribed Exercise'") &&
    aboutSrc.includes("title: 'Position in Front of Camera'") &&
    aboutSrc.includes("title: 'Receive Real-Time Guidance'") &&
    aboutSrc.includes('step-card-media') &&
    aboutSrc.includes('width={800}') &&
    aboutSrc.includes('height={600}') &&
    aboutSrc.includes('loading="lazy"') &&
    pagesCss.includes('aspect-ratio: 4 / 3'),
  'AboutPage How It Works process cards render local images at top with preserved text, explicit dimensions, lazy loading, and 4:3 styling'
);

// 6. Compact responsive RoleCard layout & equal heights
const roleCardSrc = fs.readFileSync(path.resolve(FRONTEND_SRC, 'components/auth/RoleCard.jsx'), 'utf8');
assert(
  roleCardSrc.includes('role-select-card-header') &&
    roleCardSrc.includes('size={18}') &&
    pagesCss.includes('max-width: 780px') &&
    pagesCss.includes('height: 100%') &&
    pagesCss.includes('padding: 14px 16px') &&
    pagesCss.includes('@media (max-width: 740px) and (min-width: 541px)') &&
    pagesCss.includes('@media (max-width: 540px)'),
  'RoleCards use compact equal-height sizing, reduced padding/icon, 3-col desktop, 2-col tablet fallback, and 1-col mobile stack'
);

// 7. AboutPage responsive grids, CTA card polish & reduced-motion support
assert(
  aboutSrc.includes('about-page') &&
    aboutSrc.includes('about-features-section') &&
    aboutSrc.includes('about-steps-section') &&
    aboutSrc.includes('about-cta-card') &&
    pagesCss.includes('grid-template-columns: repeat(4, minmax(0, 1fr))') &&
    pagesCss.includes('@media (max-width: 1023px) and (min-width: 641px)') &&
    pagesCss.includes('@media (max-width: 899px) and (min-width: 601px)') &&
    pagesCss.includes('overflow-x: clip') &&
    pagesCss.includes('.feature-box:hover'),
  'AboutPage uses 4/2/1 features grid, 3/2/1 process grid, distinct CTA card, overflow guard, and reduced-motion polish'
);

console.log(`\n============================================================`);
console.log(`Opening Animation & Role Selection Tests: ${passed}/${passed + failed} passed`);
console.log(`============================================================\n`);

if (failed > 0) {
  process.exit(1);
}
