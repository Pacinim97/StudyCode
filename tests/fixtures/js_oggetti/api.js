import { formatta } from './formati.js';

export const api = {
  formatta,
  maiuscolo: (x) => x.toUpperCase(),
  log(msg) { console.log(msg); },
};
