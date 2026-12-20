// Decode, orient and read the JPEG off the render thread. Sending raw RGBA
// avoids a synchronous image conversion on the first WebGL upload.
self.onmessage = async ({data: surface}) => {
  try {
    const bytes = Uint8Array.fromBase64
      ? Uint8Array.fromBase64(surface)
      : Uint8Array.from(atob(surface), c => c.charCodeAt(0));
    const image = await createImageBitmap(new Blob([bytes], {type: "image/jpeg"}), {imageOrientation: "flipY"});
    const {width, height} = image;
    const canvas = new OffscreenCanvas(width, height);
    const ctx = canvas.getContext("2d", {willReadFrequently: true});
    ctx.drawImage(image, 0, 0);
    image.close();
    const {data} = ctx.getImageData(0, 0, width, height);
    self.postMessage({width, height, pixels: data.buffer}, [data.buffer]);
  } catch (error) {
    self.postMessage({error: error.message});
  }
};
