import { useState } from 'react';
import Cookies from 'js-cookie';
import { v4 as uuidv4 } from 'uuid';

export function useDeviceId() {
  // Initialise synchronously so the WebSocket gets the real device_id on the
  // very first render (no empty-string flash that creates orphaned sessions).
  const [deviceId] = useState<string>(() => {
    if (typeof document === 'undefined') return ""; // SSR guard

    let id = Cookies.get("device_id");
    if (!id) {
      id = uuidv4();
      Cookies.set("device_id", id, {
        expires: 365,
        sameSite: "strict",
        secure: window.location.protocol === "https:",
      });
      console.log("Generated new device ID:", id);
    } else {
      console.log("Using existing device ID:", id);
    }
    return id;
  });

  return { deviceId };
}