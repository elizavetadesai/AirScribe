/** @type {import('tailwindcss').Config} */
// Theme: matcha (primary), strawberry (accent), mocha (text), oat milk (background).
const matcha = { 50: '#F3F6EC', 100: '#E3EBD3', 200: '#C9D8AE', 300: '#A9C185', 400: '#89A663', 500: '#6C8A4A', 600: '#556F39', 700: '#43582E', 800: '#344425', 900: '#26311C' }
const strawberry = { 50: '#FDF0F2', 100: '#FADCE2', 200: '#F5BAC6', 300: '#EE93A5', 400: '#E46E86', 500: '#D2506B', 600: '#B33C57', 700: '#922F47', 800: '#712539', 900: '#521B2A' }
const mocha = { 50: '#F6F0EB', 100: '#E8DCD2', 200: '#D3BFAF', 300: '#B79C88', 400: '#977A66', 500: '#7A5E4C', 600: '#5F4739', 700: '#47352B', 800: '#33261F', 900: '#221914' }
const oat = { 50: '#FFFDFA', 100: '#FBF7F1', 200: '#F4ECE2', 300: '#EBDFD1', 400: '#DCCAB6', 500: '#C6AE95', 600: '#A88E74', 700: '#86705A', 800: '#63523F', 900: '#42362A' }

export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        matcha,       // primary: actions, progress, "correct"
        strawberry,   // accent: smoothness, "different shape", highlights
        mocha,        // text and dark surfaces
        oat,          // oat-milk backgrounds and latte tiles
        // Older names used across the components map onto the new theme
        forest: matcha,
        sand: strawberry,
        bark: mocha,
        cream: oat,
      },
      fontFamily: {
        display: ['"Bricolage Grotesque"', 'Inter', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      letterSpacing: {
        'widest2': '0.2em',
      },
      borderRadius: {
        'sm': '6px',
        DEFAULT: '10px',
        'md': '12px',
        'lg': '18px',
        'xl': '22px',
        '2xl': '28px',
      },
      animation: {
        'fade-in': 'fadeIn 0.4s ease-out',
        'slide-up': 'slideUp 0.4s ease-out',
        'pulse-slow': 'pulse 2.5s cubic-bezier(0.4, 0, 0.6, 1) infinite',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(12px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
    },
  },
  plugins: [],
}
