// A photo gets smaller in the browser, before it is sent: for editing (images.js) and for a chat (app.js).
const PHOTO_SIDE = 1536, PHOTO_MOST = 4e6;       // the model works at about 1 megapixel; 4 million letters stay far below what the server takes
/** A photo as a JPEG in base64, at most 1536 pixels wide or high. Drawn again here, so the place and the camera in the file never leave the device. */
export async function shrink(from) {                     // a File, or the address of a picture that is open here
  const own = typeof from !== "string", url = own ? URL.createObjectURL(from) : from, img = new Image();
  try {
    img.src = url;
    await img.decode().catch(() => { throw new Error("This file is not a photo that can be opened here."); });
    const by = Math.min(1, PHOTO_SIDE / Math.max(img.naturalWidth, img.naturalHeight)), c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.naturalWidth * by));
    c.height = Math.max(1, Math.round(img.naturalHeight * by));
    const g = c.getContext("2d");
    g.fillStyle = "#fff";
    g.fillRect(0, 0, c.width, c.height);
    g.drawImage(img, 0, 0, c.width, c.height);
    let out = "";
    for (const quality of [0.92, 0.8, 0.6, 0.4]) { out = c.toDataURL("image/jpeg", quality); if (out.length < PHOTO_MOST) break; }
    return out;
  } finally { if (own) URL.revokeObjectURL(url); }
}

/** Is this file a picture? iPhones name them .heic, and Safari can open those. */
export const isPicture = (file) => /^image\/(?!svg)/.test(file.type) || /\.(png|jpe?g|webp|heic|heif|avif|gif)$/i.test(file.name);

/** The same, as a file to upload. */
export async function smaller(file) {
  const data = atob((await shrink(file)).split(",")[1]);
  return new File([Uint8Array.from(data, (c) => c.charCodeAt(0))], file.name.replace(/\.[^.]*$/, "") + ".jpg", { type: "image/jpeg" });
}
