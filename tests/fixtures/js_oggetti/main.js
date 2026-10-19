import { api } from './api.js';

export function usa(k) {
  api.formatta('a');
  api.maiuscolo('b');
  api.log('c');
  api[k]('d');
  return api['log']('e');
}
