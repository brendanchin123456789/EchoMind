import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [tailwindcss()],
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  build: {
    target: 'esnext',
    minify: 'terser',
    rollupOptions: {
      onwarn(warning, warn) {
        // Framer Motion also ships client directives for React server frameworks.
        if (warning.code !== 'MODULE_LEVEL_DIRECTIVE') warn(warning);
      },
    },
    lib: {
      entry: 'src/main.jsx',
      formats: ['es'],
      fileName: () => 'auth.js',
      cssFileName: 'auth',
    },
  },
});
