import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: 'dist',
    sourcemap: false,
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('@mediapipe/tasks-vision')) {
            return 'vendor-mediapipe';
          }
          if (id.includes('node_modules/react') || id.includes('node_modules/react-dom')) {
            return 'vendor-react';
          }
          if (
            id.includes('/src/pages/AdminDashboardPage') ||
            id.includes('\\src\\pages\\AdminDashboardPage') ||
            id.includes('/src/components/admin/') ||
            id.includes('\\src\\components\\admin\\') ||
            id.includes('/src/components/billing/AdminBillingPanel') ||
            id.includes('\\src\\components\\billing\\AdminBillingPanel') ||
            id.includes('/src/components/reports/AdminReportsPanel') ||
            id.includes('\\src\\components\\reports\\AdminReportsPanel')
          ) {
            return 'portal-admin';
          }
          if (
            id.includes('/src/pages/PhysioDashboardPage') ||
            id.includes('\\src\\pages\\PhysioDashboardPage') ||
            id.includes('/src/components/therapist/') ||
            id.includes('\\src\\components\\therapist\\') ||
            id.includes('/src/components/reports/PhysioReportsPanel') ||
            id.includes('\\src\\components\\reports\\PhysioReportsPanel')
          ) {
            return 'portal-physio';
          }
          return undefined;
        },
      },
    },
  },
});
