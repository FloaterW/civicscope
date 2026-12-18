import { createSocialImage, socialImageSize } from "../social-image";

export const alt = "How to read CivicScope’s GTA housing data";
export const size = socialImageSize;
export const contentType = "image/png";

export default function OpenGraphImage() {
  return createSocialImage(true);
}
