import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) => (filename.split(/[/\\]/).includes('node_modules') ? undefined : true)
			},
			// static SPA build -> can be served by any web server / nginx container
			adapter: adapter({ fallback: 'index.html' })
		})
	],
	server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
	build: { chunkSizeWarningLimit: 900 }
});
