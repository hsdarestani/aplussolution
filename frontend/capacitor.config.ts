import type { CapacitorConfig } from '@capacitor/cli';
import { KeyboardResize } from '@capacitor/keyboard';

const staging = process.env.APP_ENV === 'staging';

const config: CapacitorConfig = {
  appId: staging ? 'de.aplussolution.staging' : 'de.aplussolution.workforce',
  appName: staging ? 'A+ Solution Staging' : 'A+ Solution',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
    iosScheme: 'https',
  },
  plugins: {
    StatusBar: { style: 'DARK' },
    Keyboard: {
      resize: KeyboardResize.Body,
      resizeOnFullScreen: true,
    },
  },
};

export default config;
