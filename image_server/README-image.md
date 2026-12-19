# EIDOL picture maker (runs on a second computer)

Your main EIDOL asks this computer to draw. It works over your home Wi-Fi only.

## On the picture computer (the one with the NVIDIA GPU)
1. Copy the `image_server` folder onto it.
2. Double-click `start_image.bat`. The first run takes a while (it downloads PyTorch and the model, a few GB).
3. Windows may ask to allow network access. Tick **Private networks** and allow.
4. When it's running it prints the address (for example `http://0.0.0.0:7790`) and creates `key.txt`.
   Open `key.txt` and copy the text.

Find this computer's Wi-Fi address with `ipconfig` in a new cmd window. Look for **IPv4 Address**, for example `192.168.1.20`.

## On your main EIDOL laptop
Add these two lines to `.env` (keep the rest):

    IMAGE_URL=http://192.168.1.20:7790
    IMAGE_KEY=paste-the-text-from-key.txt

Restart EIDOL. Then in chat: *"draw a cat wearing a graduation cap"*.

## Quality settings
Set `IMAGE_QUALITY` on the picture computer (add it to `start_image.bat` or the environment):
- **`best`** (default): FLUX.1 schnell, compressed (GGUF) to fit the 4 GB GPU. Best detail. Several minutes per picture. The first run downloads many GB (the model plus its text encoders). If it fails, the server falls back to SDXL automatically and says so in its window.
- **`high`**: SDXL base 1.0, 1024 px, 30 steps. About 1 to 3 minutes.
- **`fast`**: SD-Turbo, 512 px. A few seconds, rougher.

If you get out-of-memory errors, lower `IMAGE_SIZE` to `768`.
Licences: FLUX.1 schnell is Apache 2.0 (free to use, including commercially). SDXL base is CreativeML Open RAIL++-M. SD-Turbo is non-commercial.

## Testing without the GPU
Set `IMAGE_FAKE=true` on the picture computer. It draws a plain test card, so you can check the connection first.

## Notes
- One picture at a time. A second request waits or is told to try again.
- Pictures are saved on your main laptop in `data\images`.
- Nothing is sent to the internet: the model and the prompt stay on your own machines.
