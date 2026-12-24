[Freepine user manual](README.md)

# Images that change with the data

An image can be the same on every label, or the data can choose it: a compliance mark for each
market, or a photo for each product.

1. Add an image with the image tool, and select it.
2. In **Properties**, open the list at the top. It says **The same on every label**.
3. Choose where the images are:
   - **Chosen by data, from this label**: a few marks or symbols. Freepine stores them in the
     label file.
   - **Chosen by data, from a folder**: many images, for example product photos. They stay in
     the folder.
4. In **Image name**, enter the field that gives the name of the image.

**Image name** is an [expression](expressions.md). At first it is the name of the image that you added,
in quotation marks, so every label shows that image.

## Images in the label

Use **Add images** to add more images. Each image gets the name of its file, and you can change
the name. If the field `market` contains `CE` or `UKCA`, enter `market` in **Image name**.

Capital letters do not matter, and neither does the ending of an image file: `ce` and `CE.svg`
both find the image `CE`.

## Images in a folder

**Image name** must give a file name with its ending. If the field `sku` contains `4711` and the file is
`4711.jpg`, enter `f"{sku}.jpg"`. The name can include a folder inside the chosen folder, for
example `f"photos/{sku}.jpg"`.

Freepine reads PNG, JPEG and SVG files of 32 MB or less. It does not read files outside the
folder.

On Windows, Freepine asks before it uses a network folder that a label from another person
names. Click **Allow this folder** only if you know the server.

The label stores where the folder is. When you move the label to another computer, move the
folder with it.

## Size

| Setting | What it does |
| --- | --- |
| **Fit inside the box** | Shows the full image. Parts of the box can stay empty |
| **Fill the box** | Fills the box and cuts off what does not fit |
| **Stretch** | Fills the box and changes the shape of the image |

## When an image is missing

In the editor, a red box shows the reason. The Print dialog lists the records that have no image.
To print them, choose **Print anyway**: the place of the image stays empty.

When you reprint a job, Freepine uses the images that are there now. It warns you if they are not
the images that it printed the first time.
