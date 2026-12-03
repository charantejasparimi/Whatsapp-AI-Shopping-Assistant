import AsyncStorage from '@react-native-async-storage/async-storage';

// Small preferences (the chosen language) kept on the device across restarts and reloads.
export const prefs = {
  get: (key: string) => AsyncStorage.getItem(key),
  set: (key: string, value: string) => AsyncStorage.setItem(key, value),
  remove: (key: string) => AsyncStorage.removeItem(key),
};
