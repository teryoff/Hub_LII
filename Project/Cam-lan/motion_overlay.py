"""Merge foreground fragments without cropping objects at the frame boundary."""
import cv2


def compact_bounds(contours, width, height):
    boxes=[]
    for contour in sorted(contours,key=cv2.contourArea,reverse=True):
        x,y,w,h=cv2.boundingRect(contour)
        # Whole-frame changes and thin interference bands are not objects.
        if (w>width*.94 and h>height*.90
                or w>width*.9 and h<max(3,height*.025)
                or h>height*.9 and w<max(3,width*.02)):
            continue
        left,top=max(0,x-3),max(0,y-3)
        right,bottom=min(width,x+w+3),min(height,y+h+3)
        changed=True
        while changed:
            changed=False
            for index,(bx,by,bw,bh) in enumerate(boxes):
                gap_x=max(4,width*.025)
                gap_y=max(4,height*.025)
                if left>bx+bw+gap_x or bx>right+gap_x or top>by+bh+gap_y or by>bottom+gap_y:
                    continue
                merged=(min(left,bx),min(top,by),max(right,bx+bw),max(bottom,by+bh))
                left,top,right,bottom=merged
                boxes.pop(index);changed=True;break
        boxes.append((left,top,right-left,bottom-top))
        if len(boxes)==12:break
    return boxes


def recording_jpeg(frame, original, boxes, color, quality):
    if not boxes:
        return original
    painted=frame.copy()
    red,green,blue=(int(color[start:start+2],16) for start in (1,3,5))
    for x,y,width,height in boxes:
        cv2.rectangle(painted,(x,y),(x+width-1,y+height-1),(blue,green,red),3,cv2.LINE_8)
    ok,encoded=cv2.imencode('.jpg',painted,[cv2.IMWRITE_JPEG_QUALITY,quality])
    return encoded.tobytes() if ok else original
